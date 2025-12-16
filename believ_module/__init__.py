"""
Believ Chargepoint Discovery Module

Standalone module for discovering and caching Believ chargepoints.
Generates OCPI-compliant output for consumption by ev_ocpi_pipeline.

Usage:
    python -m believ_module discover  # Initial discovery (~30 min)
    python -m believ_module refresh   # Daily refresh (~5 min)
    python -m believ_module export    # Generate OCPI file
    python -m believ_module stats     # View statistics
"""

__version__ = "1.0.0"
__author__ = "OCPI Data Discovery Project"
