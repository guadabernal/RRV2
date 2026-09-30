#!/usr/bin/env python3
"""Validate cards, dependency graph, roadmap, and concurrent ownership."""
import sys
from coordination import PlanError, repository, validate

try:
    validate(repository())
except (PlanError, OSError, ValueError) as exc:
    print(f"ERROR: {exc}", file=sys.stderr)
    sys.exit(1)
