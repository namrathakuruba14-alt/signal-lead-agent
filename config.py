"""
CONFIG LOADER (shared by every step)
====================================
Every step reads its rules from ONE settings file. Which file?
  1. the one named in the LEAD_CONFIG setting, if set
       (PowerShell:  $env:LEAD_CONFIG = "configs/gather.yaml")
  2. otherwise configs/food_v1.yaml (the original food example)
"""
import os
import yaml

DEFAULT_CONFIG = "configs/food_v1.yaml"


def config_path():
    return os.environ.get("LEAD_CONFIG", DEFAULT_CONFIG)


def load_config():
    with open(config_path(), encoding="utf-8") as f:
        return yaml.safe_load(f)
