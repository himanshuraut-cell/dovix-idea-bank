"""Seeds response schemas, prompt templates and feature configurations. Idempotent.

Existing records are matched by identifier and left unchanged, so edits made in Django Admin
are kept. No provider, API key or model is created.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.ai_engine import features as F
from apps.ai_engine.models import AIFeatureConfiguration, AIResponseSchema, PromptTemplate
from apps.ai_engine.seed_data import (
    FEATURE_MAX_OUTPUT_TOKENS, FEATURE_NAMES, PROMPTS, RESPONSE_SCHEMAS, with_plain_language,
)
from apps.ai_engine.daily_seed import DAILY_PROMPTS, DAILY_RESPONSE_SCHEMAS
from apps.ai_engine.gap_seed import GAP_PROMPTS, GAP_RESPONSE_SCHEMAS
from apps.ai_engine.department_seed import DEPARTMENT_PROMPTS, DEPARTMENT_RESPONSE_SCHEMAS
from apps.ai_engine.financial_seed import FINANCIAL_PROMPTS, FINANCIAL_RESPONSE_SCHEMAS
from apps.ai_engine.competitor_seed import COMPETITOR_PROMPTS, COMPETITOR_RESPONSE_SCHEMAS
from apps.ai_engine.virtual_seed import VIRTUAL_PROMPTS, VIRTUAL_RESPONSE_SCHEMAS
from apps.ai_engine.task_seed import TASK_PROMPTS, TASK_RESPONSE_SCHEMAS

_RAW_PROMPTS = (PROMPTS + TASK_PROMPTS + GAP_PROMPTS + DAILY_PROMPTS + DEPARTMENT_PROMPTS + FINANCIAL_PROMPTS
               + COMPETITOR_PROMPTS + VIRTUAL_PROMPTS)
# Every prompt gets the plain-language rule, so answers use short, simple words.
ALL_PROMPTS = [dict(data, system_prompt=with_plain_language(data["system_prompt"])) for data in _RAW_PROMPTS]
ALL_SCHEMAS = (RESPONSE_SCHEMAS + TASK_RESPONSE_SCHEMAS + GAP_RESPONSE_SCHEMAS + DAILY_RESPONSE_SCHEMAS
               + DEPARTMENT_RESPONSE_SCHEMAS + FINANCIAL_RESPONSE_SCHEMAS + COMPETITOR_RESPONSE_SCHEMAS + VIRTUAL_RESPONSE_SCHEMAS)
from apps.ai_engine.variables import ALLOWED_VARIABLES, find_placeholders


class Command(BaseCommand):
    help = "Seed AI response schemas, prompt templates and feature configurations (no credentials)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--update-prompts",
            action="store_true",
            help="Replace existing seeded prompt text with the current defaults. Each change is saved as a new "
                 "prompt version, so the previous text can be restored in admin.",
        )
        parser.add_argument(
            "--update-schemas",
            action="store_true",
            help="Replace existing seeded response schemas with the current defaults and bump their version.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["update_schemas"]:
            changed = 0
            for identifier, _description, builder in ALL_SCHEMAS:
                schema = AIResponseSchema.objects.filter(identifier=identifier).first()
                if schema is None:
                    continue
                current = builder()
                if schema.json_schema != current:
                    schema.json_schema = current
                    schema.version += 1
                    schema.save()
                    changed += 1
            self.stdout.write(f"Response schemas updated to current defaults: {changed}.")
        if options["update_prompts"]:
            updated = 0
            for data in ALL_PROMPTS:
                prompt = PromptTemplate.objects.filter(identifier=data["identifier"]).first()
                if prompt is None:
                    continue
                used = sorted(find_placeholders(data["user_prompt_template"]))
                if (prompt.user_prompt_template != data["user_prompt_template"]
                        or prompt.system_prompt != data["system_prompt"]):
                    prompt.system_prompt = data["system_prompt"]
                    prompt.user_prompt_template = data["user_prompt_template"]
                    prompt.supported_variables = used
                    prompt.save()
                    updated += 1
            self.stdout.write(f"Prompts updated to current defaults: {updated} (saved as new versions).")

        schemas = {}
        created_schemas = 0
        for identifier, description, builder in ALL_SCHEMAS:
            schema, created = AIResponseSchema.objects.get_or_create(
                identifier=identifier,
                defaults={"description": description, "json_schema": builder()},
            )
            schemas[identifier] = schema
            created_schemas += int(created)

        prompts = {}
        created_prompts = 0
        for data in ALL_PROMPTS:
            used = sorted(find_placeholders(data["user_prompt_template"]))
            unknown = [name for name in used if name not in ALLOWED_VARIABLES]
            if unknown:
                raise ValueError(f"Seed prompt {data['identifier']} uses unknown variables: {unknown}")
            prompt, created = PromptTemplate.objects.get_or_create(
                identifier=data["identifier"],
                defaults={
                    "name": data["name"],
                    "feature_category": data["feature_category"],
                    "system_prompt": data["system_prompt"],
                    "user_prompt_template": data["user_prompt_template"],
                    "supported_variables": used,
                },
            )
            prompts[data["feature"]] = prompt
            created_prompts += int(created)

        created_features = 0
        for identifier, name in FEATURE_NAMES.items():
            _, created = AIFeatureConfiguration.objects.get_or_create(
                identifier=identifier,
                defaults={
                    "name": name,
                    "prompt_template": prompts[identifier],
                    "response_schema": schemas[identifier],
                    "max_output_tokens": FEATURE_MAX_OUTPUT_TOKENS,
                    "is_enabled": False,
                },
            )
            created_features += int(created)

        self.stdout.write(self.style.SUCCESS(
            f"Schemas: {created_schemas} created. Prompts: {created_prompts} created. "
            f"Features: {created_features} created."
        ))
        if created_features:
            self.stdout.write(
                "Next: add a provider and models in Django Admin, then assign a primary model "
                "to each feature and enable it."
            )
