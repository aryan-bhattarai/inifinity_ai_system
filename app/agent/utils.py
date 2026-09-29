from langchain_core.messages import BaseMessage, HumanMessage

def prune_messages(messages: list[BaseMessage], num_turns: int = 2) -> list[BaseMessage]:
    """
    Prunes the message history to the last `num_turns` Human-initiated turns.
    Safely prevents token snowballing from past heavy ToolMessages without breaking active tool sequences.
    """
    human_indices = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if len(human_indices) <= num_turns:
        return messages
    return messages[human_indices[-num_turns]:]
