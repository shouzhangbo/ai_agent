import os

# Use SQLite for tests so no MySQL driver is required locally.
os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")
os.environ.setdefault("WEBHOOK_TENANT_ID", "t1")
