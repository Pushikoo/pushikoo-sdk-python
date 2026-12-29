from pushikoo_sdk import Pusher, create_app
from pushikoo_sdk.markdown import to_text


class Example(Pusher):
    name = "pushikoo-example-pusher"
    version = "0.3.0"

    async def push(self, ctx, message):
        for key in ctx.files:
            await ctx.download("pushikoo://files/" + key)
        print("\n\n".join(filter(None, [message.title, to_text(message.body)])))


app = create_app(Example())
