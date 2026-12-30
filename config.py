#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Centralized path and environment configuration for ZYCG v2."""
import os

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("ZYCG_DATA_DIR", os.path.join(ROOT_DIR, "data"))
OUT_DIR = os.environ.get("ZYCG_OUT_DIR", os.path.join(ROOT_DIR, "outputs"))
WEB_DIR = os.path.join(ROOT_DIR, "web")
VENDOR_DIR = os.path.join(ROOT_DIR, "vendor")
DB_PATH = os.path.join(DATA_DIR, "zycg.db")
PAGES_DIR = os.path.join(DATA_DIR, "pages_cache")

# Local details_cache lives inside the project data directory (migrated 2026-12-30)
DETAIL_DIR = os.environ.get("ZYCG_DETAIL_DIR", os.path.join(DATA_DIR, "details_cache"))


def ensure_dirs():
    for d in (DATA_DIR, OUT_DIR, PAGES_DIR):
        os.makedirs(d, exist_ok=True)
