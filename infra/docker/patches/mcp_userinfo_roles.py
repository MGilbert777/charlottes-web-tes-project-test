"""Patch Superset's MCP UserInfo schema to coerce Role ORM objects to strings.

Without this patch, get_instance_info fails with:
  roles.0 Input should be a valid string, input_type=Role

Run during Docker build (as root, before switching to superset user).
"""

import re

SCHEMAS_PATH = "/app/superset/mcp_service/system/schemas.py"

with open(SCHEMAS_PATH) as f:
    content = f.read()

# 1. Add field_validator to imports (if not already present)
if "field_validator" not in content:
    content = content.replace(
        "from pydantic import BaseModel, ConfigDict, Field",
        "from pydantic import BaseModel, ConfigDict, Field, field_validator",
    )

# 2. Add role coercion validator after the roles field definition
VALIDATOR_CODE = '''

    @field_validator("roles", mode="before")
    @classmethod
    def _coerce_roles(cls, v):
        if isinstance(v, list):
            return [r.name if hasattr(r, "name") else str(r) for r in v]
        return v'''

# Insert after the roles field's closing paren
ROLES_FIELD_END = (
    '        "Use this to determine what actions the user can perform."\n'
    "        ),\n"
    "    )"
)

if "_coerce_roles" not in content and ROLES_FIELD_END in content:
    content = content.replace(ROLES_FIELD_END, ROLES_FIELD_END + VALIDATOR_CODE)
    with open(SCHEMAS_PATH, "w") as f:
        f.write(content)
    print(f"Patched {SCHEMAS_PATH} successfully")
else:
    print(f"Skipped — already patched or field pattern not found")
