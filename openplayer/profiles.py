"""Optional cooperation vocabulary. Other games have no such obligations."""

from .plugins import PROFILE


def leader_args(action, args, view):
    if action in ("coop.follow@1", "coop.rally@1"):
        team = view.get(PROFILE, {})
        if team.get("contact") != "visible" or not team.get("leader_ref"):
            raise ValueError("TARGET_LOST")
        if args.get("target", team["leader_ref"]) != team["leader_ref"]:
            raise ValueError("INVALID_TARGET")
        return {**args, "target": team["leader_ref"]}
    return args


def install(room):
    if PROFILE in room.game.meta.get("provides", []):
        room.aliases.update(
            follow="coop.follow@1", rally="coop.rally@1", hold="coop.hold@1"
        )
        room.latching.add("coop.rally@1")
        room.resumable.update({"coop.follow@1", "coop.rally@1"})
        room.pauses.add("coop.hold@1")
        room.profiles.append(leader_args)
