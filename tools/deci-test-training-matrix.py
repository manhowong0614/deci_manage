"""Run the read-only training release cases with the configured application."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app
from deci.training_acceptance import test_training_matrix


if __name__ == "__main__":
    with create_app().app_context():
        test_training_matrix.main()
