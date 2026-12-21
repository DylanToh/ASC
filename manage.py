#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys
from getpass import getpass


def main():
    """Run administrative tasks."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'trms.settings')

        # Use a separate database account for migrations
    if (
        len(sys.argv) > 1
        and sys.argv[1] in {
            "migrate",
            "setup_roles",
            "setup_demo_officer"
        }
    ):
        os.environ["DB_USER"] = "trms_migrator"
        os.environ["DB_PASSWORD"] = getpass(
            "Enter migration database password: "
        )
        
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
