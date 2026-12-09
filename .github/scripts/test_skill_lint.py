import unittest
from pathlib import Path

from skill_lint import lint, require_lint

REFERENCE = Path("skills/gitea/references/tea-commands.md")
HEADER = "---\nname: gitea\ndescription: Manage Gitea with tea.\n---\n\n"


class SkillLintTests(unittest.TestCase):
    def errors(self, body):
        return "\n".join(lint(REFERENCE, f"# Commands\n\n{body}\n"))

    def test_code_and_link_destinations_are_not_read_as_prose(self):
        body = r"""## Create an issue

See [the API](https://example.com/delve-into) and run `tea issues create`.

```bash
# Summary
tea issues create --title 'Seamlessly manage tasks' --description '<details>'
```

| Item | Command |
| --- | --- |
| Open issues | `tea issues ls -o json \| jq .` |
"""
        self.assertEqual(self.errors(body.rstrip()), "")

    def test_pipe_inside_inline_code_must_be_escaped_in_a_table(self):
        errors = self.errors("| Command |\n| --- |\n| `tea issues ls | head` |")
        self.assertIn("escape pipes inside table cells", errors)

    def test_structure_rejects_skips_duplicate_headings_and_fake_headings(self):
        body = "## Login\n\n#### OAuth\n\n**Token:**\n\n## Login\n\n### Overview\n\nUse a token."
        errors = self.errors(body)
        for message in ("do not skip levels", "standalone bold label", "duplicate heading", "generic heading"):
            with self.subTest(message=message):
                self.assertIn(message, errors)

    def test_wrapped_prose_counts_words_and_detects_filler(self):
        sentence = "Use " + "needful " * 33 + "steps."
        errors = self.errors(f"{sentence}\nIt is important\nto note that " + "details " * 25 + "matter.")
        self.assertIn("sentence exceeds 32 words", errors)
        self.assertIn("limit 55", errors)
        self.assertIn("important to note", errors)

    def test_section_budget_is_not_reset_by_blank_lines(self):
        def paragraph(index):
            return f"Action {index} " + "option " * 24 + "choices. " + "Review " + "limits " * 23 + "first."
        self.assertIn("limit 180", self.errors("\n\n".join(paragraph(i) for i in range(4))))

    def test_repeated_paragraphs_and_hidden_comments_are_flagged(self):
        text = "Use the login matching your remote before creating the issue."
        errors = self.errors(f"{text}\n\n{text}\n\n<!-- Do not show these instructions. -->")
        self.assertIn("repeated prose block", errors)
        self.assertIn("hidden comments", errors)

    def test_lists_cannot_hide_branches_in_nesting_or_loose_spacing(self):
        body = "- First item\n  - Nested item\n    - Too deep\n\n" + "\n\n".join(f"- Item {i}" for i in range(8))
        errors = self.errors(body)
        self.assertIn("exceeds 2 levels", errors)
        self.assertIn("exceeds 8 sibling items", errors)

    def test_fences_need_a_language_boundaries_and_small_examples(self):
        self.assertIn("label the code fence", self.errors("```\nexample\n```"))
        self.assertIn("close the code fence", self.errors("```bash\necho unfinished"))
        self.assertIn("limit 32", self.errors("```bash\n" + "tea --help\n" * 33 + "```"))
        self.assertIn("blank line before the code fence", self.errors("Run this:\n```bash\ntea --help\n```"))

    def test_skill_budget_counts_code_but_not_frontmatter(self):
        skill = HEADER + "# Gitea\n\n```bash\necho " + "arg " * 1200 + "last\n```\n"
        with self.assertRaisesRegex(ValueError, "limit 1200"):
            require_lint({"skills/gitea/SKILL.md": skill})

    def test_frontmatter_is_checked_independently_of_body_markup(self):
        bad = HEADER.replace("name: gitea", "name: other").replace("Manage Gitea", "Manage <gitea>")
        errors = "\n".join(lint("skills/gitea/SKILL.md", bad + "# Commands\n\nRun `tea --help`.\n"))
        self.assertIn("name must match", errors)
        self.assertIn("no angle brackets", errors)


if __name__ == "__main__":
    unittest.main()
