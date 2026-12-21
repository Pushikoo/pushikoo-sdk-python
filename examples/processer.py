from pushikoo_sdk import Dropped, Processer, create_app
from pushikoo_sdk.markdown import map_text


class Example(Processer):
    name = "pushikoo-example-processer"
    version = "0.1.0"

    def process(self, ctx, message):
        if message.body == "DROP":
            return Dropped(reason="Filtered")
        message.body = map_text(
            message.body, lambda text: text.replace("Example", "Hello")
        )
        return message


app = create_app(Example())
