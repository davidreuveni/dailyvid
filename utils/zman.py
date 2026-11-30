from utils.dailyvid import load_dailyvid_module
from utils.logging_config import setup_dailypic_logging


_dailyvid_zman = load_dailyvid_module("zman", "utils/zman.py")
check_zman_melacha = _dailyvid_zman.check_zman_melacha


if __name__ == "__main__":
    setup_dailypic_logging()
    check_zman_melacha()
