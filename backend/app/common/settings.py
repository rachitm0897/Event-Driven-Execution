import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv(
        "DATABASE_URL", "postgresql://trading:trading@localhost:5432/trading"
    )
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    kafka_bootstrap_servers: str = os.getenv(
        "KAFKA_BOOTSTRAP_SERVERS", "localhost:19092"
    )
    market_data_provider: str = os.getenv("MARKET_DATA_PROVIDER", "mock").lower()
    mock_quote_interval_seconds: float = float(
        os.getenv("MOCK_QUOTE_INTERVAL_SECONDS", "1")
    )
    broker_provider: str = os.getenv("BROKER_PROVIDER", "mock").lower()
    mock_fill_delay_seconds: float = float(
        os.getenv("MOCK_FILL_DELAY_SECONDS", "0.5")
    )
    ibkr_host: str = os.getenv("IBKR_HOST", "host.docker.internal")
    ibkr_port: int = int(os.getenv("IBKR_PORT", "7497"))
    ibkr_client_id: int = int(os.getenv("IBKR_CLIENT_ID", "21"))
    ibkr_broker_client_id: int = int(os.getenv("IBKR_BROKER_CLIENT_ID", "22"))
    ibkr_order_timeout_seconds: float = float(
        os.getenv("IBKR_ORDER_TIMEOUT_SECONDS", "60")
    )


settings = Settings()
