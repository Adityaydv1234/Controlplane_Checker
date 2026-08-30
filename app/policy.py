"""Governance layer: loads per-use-case policy from policies.yaml."""
import os
from functools import lru_cache

import yaml

_POLICY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "policies.yaml")


@lru_cache(maxsize=1)
def _load_raw() -> dict:
    with open(_POLICY_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_policy(use_case: str) -> dict:
    raw = _load_raw()
    policy = raw["use_cases"].get(use_case, raw["defaults"])
    policy = dict(policy)
    policy["use_case"] = use_case
    policy["policy_version"] = raw.get("version", 1)
    return policy


def list_use_cases() -> list:
    raw = _load_raw()
    return list(raw["use_cases"].keys())


def reload_policies():
    """Clears the cache so an edited policies.yaml is picked up without a restart."""
    _load_raw.cache_clear()
