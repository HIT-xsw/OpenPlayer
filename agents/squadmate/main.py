"""This policy has no game IDs, coordinates, server access or model dependency."""

from openplayer.sdk import run_agent


def decide(ctx):
    team = ctx.view["coop.squad@1"]
    if ctx.active or team["contact"] != "visible" or not team.get("leader_ref"):
        return ctx.abstain()
    return ctx.intent("coop.follow@1", target=team["leader_ref"])


if __name__ == "__main__":
    run_agent(decide)
