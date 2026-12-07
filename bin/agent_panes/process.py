"""Subprocess helpers shared by the Core and tmux connections."""
import subprocess as sp


def output(*args):
    return sp.check_output(args, text=True).rstrip("\n")


async def stop_process(process):
    if process.returncode is None:
        try:
            process.terminate()
        except ProcessLookupError:
            pass
    await process.wait()
