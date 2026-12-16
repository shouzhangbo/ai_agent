from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    auth_mode: str = "dev"  # dev | jwt
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"

    database_url: str = "mysql+pymysql://agent:agent@mysql:3306/agent_platform?charset=utf8mb4"

    temporal_address: str = "temporal:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "agent-root"

    redis_url: str = "redis://redis:6379/0"

    object_store_endpoint: str = "minio:9000"
    object_store_access_key: str = "minio"
    object_store_secret_key: str = "minio123"
    object_store_bucket: str = "agent"
    object_store_secure: bool = False

    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    mcp_endpoint: str = ""

    feishu_verification_token: str = ""
    feishu_tenant_id: str = "tenant-1"
    feishu_auto_process: bool = True
    feishu_bot_webhook: str = ""
    feishu_bot_secret: str = ""
    github_webhook_secret: str = ""
    webhook_token: str = ""
    webhook_tenant_id: str = "tenant-1"

    scan_interval_seconds: float = 30.0
    scheduler_interval_seconds: float = 30.0
    reconciler_interval_seconds: float = 30.0
    reconciler_batch_size: int = 200
    device_tool_timeout_seconds: float = 30.0
    device_notify_timeout_seconds: float = 8.0
    device_gateway_url: str = "http://device-gateway:8100"
    hzb_qoder_device_id: str = "hzb-qoder"
    internal_token: str = "dev-internal"
    connection_sync_interval_seconds: float = 300.0
    skill_sandbox_image: str = ""
    skill_script_timeout_seconds: float = 30.0

    workflow_version: str = "agent-v1"
    application_version: str = "0.1.0"

    dispatcher_poll_seconds: float = 1.0
    relay_poll_seconds: float = 1.0
    max_active_executions_per_tenant: int = 20
    max_parallel_tasks_per_execution: int = 8
    agent_max_steps: int = 8
    tool_result_max_chars: int = 20000
    memory_max_items: int = 200
    scheduler_max_catchup_occurrences: int = 20
    relay_max_attempts: int = 10
    event_retention_days: int = 30
    api_rate_limit_per_minute: int = 600
    rate_limit_backend: str = "memory"  # memory | redis
    mcp_allow_stdio: bool = False
    mcp_discovery_timeout_seconds: float = 10.0
    artifact_max_bytes: int = 10 * 1024 * 1024
    otel_enabled: bool = False
    otel_service_name: str = "ai-agent-cloud"
    otel_exporter_otlp_endpoint: str = ""


settings = Settings()
