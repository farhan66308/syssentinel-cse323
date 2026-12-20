import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if len(sys.argv) > 2 and sys.argv[1] == "-m" and sys.argv[2] == "syssentinel.lab":
        from syssentinel import lab
        getattr(lab, sys.argv[3])()
    else:
        from syssentinel.app import main
        main()
