"""Negative control. No commands, even with a valid leader."""

from openplayer.sdk import run_agent

if __name__ == "__main__":
    run_agent(lambda ctx: ctx.abstain())
