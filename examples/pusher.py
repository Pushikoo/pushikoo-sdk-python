from pushikoo_sdk import Pusher, create_app
from pushikoo_sdk.markdown import format_message, to_text


class Example(Pusher):
    name = "pushikoo-example-pusher"
    version = "0.3.0"

    async def push(self, ctx, message):
        for key in ctx.files:
            await ctx.download("pushikoo://files/" + key)
        print(to_text(format_message(message, timezone=ctx.timezone)))


app = create_app(Example())
