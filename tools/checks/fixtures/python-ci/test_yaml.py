# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""PyYAML is installed for the tests under coverage: a script that skips its
YAML cases without it would report their lines as uncovered."""

import yaml

assert yaml.safe_load("jobs: {a: [1, 2]}") == {"jobs": {"a": [1, 2]}}
print("test_yaml: ok")
