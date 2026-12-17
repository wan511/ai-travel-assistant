"""Stop only process trees launched by the project's current supervisor."""
import sys

import psutil


def main():
    owned: dict[int, psutil.Process] = {}
    for value in sys.argv[1:]:
        try:
            parent = psutil.Process(int(value))
            for process in [*parent.children(recursive=True), parent]:
                owned[process.pid] = process
        except psutil.NoSuchProcess:
            continue
    for process in reversed(list(owned.values())):
        try:
            process.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(list(owned.values()), timeout=3)
    for process in alive:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass


if __name__ == "__main__":
    main()
