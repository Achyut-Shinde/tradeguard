"""A stand-in for a LangChain chat model: returns preset structured outputs, records what it was asked."""


class FakeStructured:
    def __init__(self, parent, schema):
        self.parent, self.schema = parent, schema

    def invoke(self, messages):
        self.parent.calls.append((self.schema.__name__, messages))
        answer = self.parent.answers[self.schema.__name__]
        return answer(messages) if callable(answer) else answer


class FakeLLM:
    model_name = "fake-llm"

    def __init__(self, **answers):
        self.answers, self.calls = answers, []

    def with_structured_output(self, schema):
        return FakeStructured(self, schema)
