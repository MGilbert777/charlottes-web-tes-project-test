FROM apache/superset:6.1.0rc1

USER root

RUN uv pip install --no-cache-dir \
    sqlalchemy-bigquery \
    psycopg2-binary \
    google-cloud-bigquery \
    google-api-core \
    google-cloud-core \
    "sqlalchemy<2.0" \
    "apache-superset[fastmcp]"

ENV SUPERSET_SECRET_KEY=temporary_long_secret_key_for_initialization_purposes

# Patch UserInfo Pydantic model: coerce Role ORM objects → strings
# so the MCP get_instance_info tool works without validation errors.
COPY patches/mcp_userinfo_roles.py /tmp/mcp_userinfo_roles.py
RUN python /tmp/mcp_userinfo_roles.py && rm /tmp/mcp_userinfo_roles.py

USER superset
