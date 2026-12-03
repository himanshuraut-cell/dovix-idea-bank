from django.test import SimpleTestCase

from apps.core.templatetags.ui_format import ai_text, readable, status_class


class ReadableLabelTests(SimpleTestCase):
    def test_statuses_become_readable(self):
        self.assertEqual(readable("not_met"), "Not met")
        self.assertEqual(readable("in_progress"), "In progress")
        self.assertEqual(readable("HIGH"), "High")
        self.assertEqual(readable(None), "")

    def test_status_class_is_a_safe_modifier(self):
        self.assertEqual(status_class("not_met"), "not-met")
        self.assertEqual(status_class("Not Met"), "not-met")
        self.assertEqual(status_class("x\"><script>"), "xscript")


class AITextTests(SimpleTestCase):
    def test_script_and_html_from_the_model_are_escaped(self):
        rendered = str(ai_text("Hello <script>alert(1)</script> **bold**"))
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)
        self.assertIn("<strong>bold</strong>", rendered)

    def test_headings_lists_and_paragraphs_are_structured(self):
        text = "## Pricing\nRaise it slowly.\n\n- First step\n- Second step\n\n1. Measure\n2. Decide"
        rendered = str(ai_text(text))
        self.assertIn('<h4 class="ui-ai-heading">Pricing</h4>', rendered)
        self.assertIn("<p>Raise it slowly.</p>", rendered)
        self.assertEqual(rendered.count("<li>"), 4)
        self.assertIn('<ul class="ui-ai-list">', rendered)
        self.assertIn('<ol class="ui-ai-list">', rendered)

    def test_empty_text_renders_nothing(self):
        self.assertEqual(str(ai_text("")), "")
        self.assertEqual(str(ai_text(None)), "")
