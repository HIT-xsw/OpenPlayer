from openplayer.sdk import run_agent


def choose(ctx):
    return ctx.intent("cards.play@1", card=min(ctx.choices))


if __name__ == "__main__":
    run_agent(choose)
