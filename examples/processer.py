from pushikoo_sdk import Dropped, Processer, create_app
from pushikoo_sdk.markdown import to_text


class Example(Processer):
    name = "pushikoo-example-processer"
    version = "0.1.0"

    def process(self, ctx, message):
        if to_text(message.body) == "DROP":
            return Dropped(reason="Filtered")
        if message.title:
            message.title = message.title.replace("Example", "Hello")
        return message


app = create_app(Example())
