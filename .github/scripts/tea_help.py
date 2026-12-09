"""Collect observed tea CLI help without running any command actions."""

import argparse
import hashlib
import json
import lzma
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

IMAGE = "python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3"
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
HEADING = re.compile(r"^ {0,2}([A-Z][A-Z ]{2,}?):? *$")
COMMAND = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
MAX_REPORT_BYTES = 90_000  # The workflow transports one JSON value in an environment variable.
MAX_BINARY_BYTES = 64 * 1024 * 1024


def help_sections(text):
    sections, heading = {}, None
    for line in ANSI.sub("", text).splitlines():
        match = HEADING.fullmatch(line)
        if match:
            heading = match[1]
        elif heading and line.strip():
            sections.setdefault(heading, []).append(line.strip())
    return sections


def signature(line):
    return re.split(r"\t| {2,}", line, maxsplit=1)[0].strip()


def command_rows(lines):
    for line in lines:
        names = [name.strip() for name in signature(line).split(",")]
        if all(COMMAND.fullmatch(name) for name in names) and names[0] != "help":
            yield names


def inspect_cli(binary, version):
    binary = Path(binary).resolve()
    with tempfile.TemporaryDirectory() as home:
        env = {"HOME": home, "XDG_CONFIG_HOME": home, "LANG": "C.UTF-8", "NO_COLOR": "1"}

        def invoke(*args):
            result = subprocess.run((binary, *args), cwd=home, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=5, check=True)
            if len(result.stdout) > 65_536:
                raise ValueError("tea help output exceeds 64 KiB")
            return result.stdout.decode("utf-8")

        reported = ANSI.sub("", invoke("--version")).strip()
        if not re.match(rf"^(?:Version:\s*)?v?{re.escape(version[1:])}(?:\s|$)", reported):
            raise ValueError(f"Released binary did not identify itself as tea {version}: {reported!r}")
        pending = [((), [])]
        commands = {}
        while pending:
            path, aliases = pending.pop()
            name = " ".join(("tea", *path))
            if name in commands or len(commands) >= 500 or len(path) >= 12:
                raise ValueError(f"Unexpected command tree while probing {name}")
            sections = help_sections(invoke(*path, "--help"))
            usage = sections.get("USAGE")
            if not usage:
                raise ValueError(f"No usage shown for {name} --help")
            names = sections.get("NAME")
            if names and names[0].split(" - ", 1)[0] != name:
                raise ValueError(f"{name} --help identified a different command")
            options = [signature(line) for heading in ("OPTIONS", "GLOBAL OPTIONS")
                       for line in sections.get(heading, ()) if line.startswith("-")]
            commands[name] = {"aliases": aliases, "usage": usage, "options": options}
            pending.extend(((*path, primary), rest) for primary, *rest in command_rows(sections.get("COMMANDS", ())))
        if len(commands) == 1:
            raise ValueError("tea --help did not expose a subcommand tree")
        return commands


def checked_digest(checksums, asset):
    matches = [digest for digest, name in re.findall(r"(?m)^([a-f0-9]{64})[ \t]+\*?(\S+)\s*$", checksums)
               if name == asset]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one SHA-256 entry for {asset}")
    return matches[0]


def download_tea(version, destination):
    from tea_evidence import UPSTREAM, bounded_read, tag

    base = f"{UPSTREAM}/releases/download/{tag(version)}"
    asset = f"tea-{version[1:]}-linux-amd64.xz"
    with urlopen(f"{base}/checksums.txt", timeout=30) as response:
        checksums = bounded_read(response, 64 * 1024, "tea checksums").decode("ascii")
    digest = checked_digest(checksums, asset)
    with urlopen(f"{base}/{asset}", timeout=60) as response:
        compressed = bounded_read(response, 32 * 1024 * 1024, asset)
    if hashlib.sha256(compressed).hexdigest() != digest:
        raise ValueError(f"Official checksum does not match {asset}")
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=128 * 1024 * 1024)
    binary = decoder.decompress(compressed, max_length=MAX_BINARY_BYTES + 1)
    if len(binary) > MAX_BINARY_BYTES or not decoder.eof or decoder.unused_data:
        raise ValueError(f"Unexpected XZ data in {asset}")
    destination.write_bytes(binary)
    destination.chmod(0o755)


def probe_release(version):
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "tea"
        download_tea(version, binary)
        probe = Path(__file__).resolve()
        command = (
            "docker", "run", "--rm", "--platform", "linux/amd64", "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
            "--memory", "256m", "--cpus", "1", "--user", "65534:65534",
            "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777", "--workdir", "/tmp",
            "--mount", f"type=bind,src={binary},dst=/tea,readonly",
            "--mount", f"type=bind,src={probe},dst=/probe.py,readonly",
            IMAGE, "python", "-IB", "/probe.py", "scan", "/tea", version,
        )
        result = subprocess.run(command, stdout=subprocess.PIPE, timeout=150, check=True)
        return json.loads(result.stdout)


def build_report(previous, target, old, new):
    report = {
        "previous_tea": previous,
        "next_tea": target,
        "target_help": new,
        "previous_help_where_different": {name: old.get(name) for name in sorted(old.keys() | new.keys())
                                          if old.get(name) != new.get(name)},
    }
    encoded = json.dumps(report, separators=(",", ":"), sort_keys=True)
    if len(encoded) > MAX_REPORT_BYTES:
        raise ValueError("Observed CLI help exceeds the workflow report limit")
    return encoded


def read_report(raw, previous, target):
    if not raw or len(raw) > MAX_REPORT_BYTES:
        raise ValueError("Review requires a bounded report from the CLI help job")
    report = json.loads(raw)
    if (report["previous_tea"], report["next_tea"]) != (previous, target):
        raise ValueError("Observed CLI help does not match the versions under review")
    if "tea" not in report["target_help"] or len(report["target_help"]) < 2:
        raise ValueError("Observed CLI help is missing the target command tree")
    return report


def collect():
    from tea_maintenance import baseline, output, target, working

    previous, latest = baseline(working), target()
    old, new = probe_release(previous), probe_release(latest)
    report = build_report(previous, latest, old, new)
    print(f"Observed real --help for {len(old)} tea {previous} and {len(new)} tea {latest} command paths.")
    for name in sorted(new.keys() - old.keys()):
        print(f"New help path: {name}")
    output(report=report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("collect")
    scan = commands.add_parser("scan")
    scan.add_argument("binary")
    scan.add_argument("version")
    args = parser.parse_args()
    try:
        if args.action == "collect":
            collect()
        else:
            print(json.dumps(inspect_cli(args.binary, args.version), ensure_ascii=True))
    except (ValueError, KeyError, OSError, lzma.LZMAError, subprocess.SubprocessError) as error:
        sys.exit(f"Tea CLI help check stopped: {str(error)!r}")


if __name__ == "__main__":
    main()
