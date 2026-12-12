#!/usr/bin/env python
"""Django command line for the Hukko API."""
import os
import sys

if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hukko_api.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)
