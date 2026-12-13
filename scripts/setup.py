"""Create a local .env without replacing an existing configuration."""
import base64
from pathlib import Path
import secrets

root = Path(__file__).resolve().parents[1]
values = {
    "JWT_SECRET_KEY": secrets.token_urlsafe(48),
    "ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
    "POSTGRES_PASSWORD": secrets.token_hex(24),
}
template = (root / ".env.example").read_text(encoding="utf-8")
for key, value in values.items():
    template = template.replace(f"{key}=\n", f"{key}={value}\n")
try:
    with (root / ".env").open("x", encoding="utf-8") as output:
        output.write(template)
except FileExistsError:
    print("Using the existing .env file.")
else:
    print("Created .env with unique local secrets.")
