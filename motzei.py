#!/usr/bin/env python3

from utils.dailyvid import load_dailyvid_module


_dailyvid_motzei = load_dailyvid_module("motzei", "motzei.py")
main = _dailyvid_motzei.main


if __name__ == "__main__":
    main()
