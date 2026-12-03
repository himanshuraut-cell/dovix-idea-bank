from django import forms

from .models import BusinessDepartment, Task

INPUT = {"class": "form-input"}
PHASE_CHOICES = [("", "No phase")] + [(str(n), f"Phase {n}") for n in range(1, 6)]


class TaskForm(forms.Form):
    title = forms.CharField(label="Task", max_length=200, required=False, widget=forms.TextInput(attrs=INPUT))
    description = forms.CharField(label="Description", required=False, max_length=5000,
                                  widget=forms.Textarea(attrs={**INPUT, "rows": 3}))
    phase_number = forms.ChoiceField(label="Roadmap phase", choices=PHASE_CHOICES, required=False,
                                     widget=forms.Select(attrs=INPUT))
    department = forms.ModelChoiceField(label="Department", queryset=BusinessDepartment.objects.none(),
                                        required=False, empty_label="No department",
                                        widget=forms.Select(attrs=INPUT))
    priority = forms.ChoiceField(label="Priority", choices=Task.Priority.choices, initial="medium",
                                 required=False, widget=forms.Select(attrs=INPUT))
    start_date = forms.DateField(label="Start date", required=False, widget=forms.DateInput(attrs={**INPUT, "type": "date"}))
    due_date = forms.DateField(label="Due date", required=False, widget=forms.DateInput(attrs={**INPUT, "type": "date"}))
    estimated_duration_days = forms.IntegerField(label="Estimated days", required=False, min_value=0, max_value=3650,
                                                 widget=forms.NumberInput(attrs=INPUT))
    estimated_cost = forms.DecimalField(label="Estimated cost", required=False, min_value=0, max_digits=14,
                                        decimal_places=2, widget=forms.NumberInput(attrs=INPUT))
    actual_cost = forms.DecimalField(label="Actual cost", required=False, min_value=0, max_digits=14,
                                     decimal_places=2, widget=forms.NumberInput(attrs=INPUT))
    required_resources = forms.CharField(label="Required resources", required=False, max_length=2000,
                                         widget=forms.Textarea(attrs={**INPUT, "rows": 2}),
                                         help_text="One per line.")
    completion_criteria = forms.CharField(label="Completion criteria", required=False, max_length=3000,
                                          widget=forms.Textarea(attrs={**INPUT, "rows": 3}),
                                          help_text="One per line. Each should be something you can check.")
    expected_outcome = forms.CharField(label="Expected outcome", required=False, max_length=1000,
                                       widget=forms.Textarea(attrs={**INPUT, "rows": 2}))
    recommended_steps = forms.CharField(label="Recommended steps", required=False, max_length=3000,
                                        widget=forms.Textarea(attrs={**INPUT, "rows": 3}),
                                        help_text="One per line, in order.")
    version = forms.IntegerField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, execution=None, **kwargs):
        super().__init__(*args, **kwargs)
        if execution is not None:
            self.fields["department"].queryset = BusinessDepartment.objects.filter(
                execution=execution, status=BusinessDepartment.Status.ACTIVE)

    def clean(self):
        cleaned = super().clean()
        start, due = cleaned.get("start_date"), cleaned.get("due_date")
        if start and due and due < start:
            self.add_error("due_date", "The due date cannot be before the start date.")
        return cleaned

    def apply_to(self, task):
        data = self.cleaned_data
        task.title = (data.get("title") or "").strip() or "Untitled task"
        task.description = data.get("description", "").strip()
        phase = data.get("phase_number")
        task.phase_number = int(phase) if phase else None
        task.department = data.get("department")
        task.priority = data.get("priority") or "medium"
        task.start_date = data.get("start_date")
        task.due_date = data.get("due_date")
        task.estimated_duration_days = data.get("estimated_duration_days") or None
        task.estimated_cost = data.get("estimated_cost")
        task.actual_cost = data.get("actual_cost")
        task.required_resources = data.get("required_resources", "").strip()
        task.completion_criteria = data.get("completion_criteria", "").strip()
        task.expected_outcome = data.get("expected_outcome", "").strip()
        task.recommended_steps = data.get("recommended_steps", "").strip()
        return task
