"""Root conftest — ensures project root is on sys.path for all tests."""
import sys
import os

# Add project root to path so imports work without sys.path.insert hacks
sys.path.insert(0, os.path.dirname(__file__))
