"""Create local-only credentials without overwriting an existing .env."""

from pathlib import Path
import secrets


def main() -> None:
    destination = Path(__file__).resolve().parents[1] / ".env"
    if destination.exists():
        print("Existing .env preserved.")
        return
    app_password = secrets.token_urlsafe(24)
    redis_password = secrets.token_urlsafe(24)
    values = {
        "APP_MODE": "local", "APP_PROFILE": "demo", "MODEL_MODE": "stub",
        "SEED_VERSION": "demo_v1", "PERSONA_VERSION": "persona_v1",
        "PROMPT_VERSION": "prompt_v1", "RULE_VERSION": "rule_v1",
        "MYSQL_DATABASE": "chronoweaver", "MYSQL_USER": "chronoweaver",
        "MYSQL_ROOT_PASSWORD": secrets.token_urlsafe(24), "MYSQL_PASSWORD": app_password,
        "MYSQL_PORT": "13306", "REDIS_PASSWORD": redis_password, "REDIS_PORT": "16379",
        "DATABASE_URL": f"mysql+pymysql://chronoweaver:{app_password}@127.0.0.1:13306/chronoweaver?charset=utf8mb4",
        "REDIS_URL": f"redis://:{redis_password}@127.0.0.1:16379/0",
        "DEMO_ACCESS_TOKEN": secrets.token_urlsafe(32), "ADMIN_TOKEN": secrets.token_urlsafe(32),
        "MAAS_API_KEY": "", "MAAS_BASE_URL": "https://api.modelarts-maas.com/v2/chat/completions",
        "MAAS_MODEL": "deepseek-v4.1-flash-1017",
    }
    with destination.open("x", encoding="utf-8") as output:
        output.write("\n".join(f"{key}={value}" for key, value in values.items()) + "\n")
    print("Created .env with random local credentials; values are not printed.")


if __name__ == "__main__":
    main()
