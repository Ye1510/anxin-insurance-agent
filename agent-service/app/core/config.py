import os
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, computed_field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict

# 以当前文件为基准，向上找2级父目录
APP_ROOT = Path(__file__).resolve().parents[2]

class EnvSettings(BaseSettings):
    """公共settings，配置.env文件位置"""
    model_config = SettingsConfigDict(
        env_file=(APP_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

class JWTSettings(EnvSettings):
    jwt_secret: str = Field(alias="JWT_SECRETE")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

class RAGSettings(EnvSettings):
    """RAG相关配置"""
    mineru_token: str = Field(alias="MINERU_TOKEN", default="")
    embedding_api_key: str = Field(alias="EMBEDDING_API_KEY")
    embedding_model: str = Field(alias="EMBEDDING_MODEL", default="text-embedding-v4")
    embedding_base_url: str = Field(
        alias="EMBEDDING_BASE_URL",
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
    )
    embedding_dim: int = Field(alias="EMBEDDING_DIM", default=1024)

    # Rerank 接口配置：支持标准扁平 /v1/rerank（阿里云百炼 qwen3-rerank / SiliconFlow / Cohere）
    # 以及阿里云百炼原生 /services/rerank/text-rerank/text-rerank（gte-rerank-v2）
    rerank_api_url: str = Field(
        alias="RERANK_API_URL",
        default="https://dashscope.aliyuncs.com/compatible-api/v1/reranks",
    )
    rerank_model: str = Field(
        validation_alias=AliasChoices("RERANK_MODEL", "RERANKER_MODEL"),
        default="qwen3-rerank",
    )
    rerank_api_key: str = Field(
        validation_alias=AliasChoices("RERANK_API_KEY", "RERANKER_API_KEY"),
        default="",
    )
    rerank_fetch_k: int = Field(alias="RERANK_FETCH_K", default=10)
    rerank_timeout: float = Field(alias="RERANK_TIMEOUT", default=15.0)
    rerank_on_failure: Literal["rrf", "raise"] = Field(
        alias="RERANK_ON_FAILURE",
        default="rrf",
    )

class AppSettings(EnvSettings):
    """应用相关配置"""
    name: str = Field(alias="APP_NAME")
    host: str = Field(alias="APP_HOST", default="127.0.0.1")
    port: int = Field(alias="APP_PORT", default=8001)
    debug: bool = Field(alias="APP_DEBUG", default=True, description="是否开启FastAPI的DEBUG模式")
    enable_demo_login: bool = Field(
        alias="APP_ENABLE_DEMO_LOGIN",
        default=True,
        description="是否开启一键体验演示账号登录接口",
    )

class DatabaseSettings(EnvSettings):
    """数据库相关配置"""
    host: str = Field(alias="DB_HOST", default="localhost")
    port: int = Field(alias="DB_PORT", default=5432)
    name: str = Field(alias="DB_NAME", default="insurance")
    user: str = Field(alias="DB_USER", default="insurance")
    password: str = Field(alias="DB_PASSWORD", default="insurance123")
    echo: bool = Field(alias="DB_ECHO", default=False)
    pool_size: int = Field(alias="DB_POOL_SIZE", default=5)
    max_overflow: int = Field(alias="DB_MAX_OVERFLOW", default=10)
    pool_recycle: int = Field(alias="DB_POOL_RECYCLE", default=1800)

    def build_url(self, scheme: str) -> str:
        # 避免 Windows 下 psycopg 解析 localhost 到 IPv6 ::1 连接超时
        host = "127.0.0.1" if self.host == "localhost" else self.host
        return PostgresDsn.build(
            scheme=scheme,
            host=host,
            port=self.port,
            username=self.user,
            password=self.password,
            path=self.name,
        ).encoded_string()

    @computed_field
    @property
    def get_url(self) -> str:
        return self.build_url("postgresql+asyncpg")

    @computed_field
    @property
    def get_checkpointer_url(self) -> str:
        return self.build_url("postgresql")


class LLMSettings(EnvSettings):
    """模型相关配置"""
    api_key: str = Field(alias="DEEPSEEK_API_KEY")
    chat_model: str = Field(alias="CHAT_MODEL", default="DeepSeek-V4.1-Flash")
    base_url: str = Field(alias="BASE_URL", default="https://api.deepseek.com/v1")

class LoggingSettings(EnvSettings):
    """日志相关配置"""
    level: str = Field(alias="LOGGING_LEVEL", default="INFO")


class GuardSettings(EnvSettings):
    """公网防盗刷与防反代配置"""
    chat_max_message_chars: int = Field(alias="GUARD_CHAT_MAX_CHARS", default=500, ge=1)
    chat_per_ip_per_minute: int = Field(alias="GUARD_CHAT_IP_PER_MIN", default=8, ge=1)
    chat_per_user_per_minute: int = Field(alias="GUARD_CHAT_USER_PER_MIN", default=10, ge=1)
    chat_daily_global_quota: int = Field(alias="GUARD_CHAT_DAILY_QUOTA", default=200, ge=1)
    chat_max_concurrent: int = Field(alias="GUARD_CHAT_MAX_CONCURRENT", default=4, ge=1)
    auth_per_ip_per_minute: int = Field(alias="GUARD_AUTH_IP_PER_MIN", default=20, ge=1)
    allowed_hosts: str = Field(alias="GUARD_ALLOWED_HOSTS", default="")
    trust_proxy_headers: bool = Field(alias="GUARD_TRUST_PROXY", default=True)

    @property
    def allowed_host_set(self) -> set[str]:
        hosts: set[str] = set()
        for raw in self.allowed_hosts.split(","):
            item = raw.strip().lower()
            if not item:
                continue
            # Strip optional port (skip IPv6 bracket handling complexities beyond standard form)
            if item.startswith("[") and "]" in item:
                host = item[1 : item.index("]")]
            else:
                host = item.split(":", 1)[0]
            if host:
                hosts.add(host)
        return hosts


class Settings(BaseSettings):
    app: AppSettings = Field(default_factory=AppSettings)
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    rag: RAGSettings = Field(default_factory=RAGSettings)
    jwt: JWTSettings = Field(default_factory=JWTSettings)
    guard: GuardSettings = Field(default_factory=GuardSettings)

# 直接初始化 Settings 类
settings = Settings()