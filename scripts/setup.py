"""Create an environment file for local development or CI."""
from argparse import ArgumentParser
import base64
import os
from pathlib import Path
import secrets
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / ".env.example"


def create_environment(destination: Path) -> bool:
    if destination.is_file():
        return False

    lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
    secrets_by_name = {
        "JWT_SECRET_KEY": secrets.token_urlsafe(48),
        "ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
        "POSTGRES_PASSWORD": secrets.token_hex(24),
    }
    for name, value in secrets_by_name.items():
        placeholder = f"{name}="
        if lines.count(placeholder) != 1:
            raise ValueError(f"Expected one empty {name} entry in {TEMPLATE.name}.")
        lines[lines.index(placeholder)] = f"{name}={value}"

    destination.parent.mkdir(parents=True, exist_ok=True)
    # Publish the complete private file without replacing an existing one.
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=destination.parent,
                                prefix=".sentriq-env-", delete=False) as output:
            temporary = Path(output.name)
            output.write("\n".join(lines) + "\n")
        try:
            os.link(temporary, destination)
        except FileExistsError:
            if not destination.is_file():
                raise
            return False
        return True
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".env",
                        help="Path for an isolated environment file. Defaults to the project .env.")
    destination = parser.parse_args().output
    try:
        created = create_environment(destination)
    except (OSError, ValueError) as error:
        parser.exit(1, f"SentriQ environment setup failed: {error}\n")
    if created:
        print(f"Created {destination} with generated secrets.")
    else:
        print(f"Using the existing environment file at {destination}.")


if __name__ == "__main__":
    main()
