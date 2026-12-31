import os
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import MessagesState, StateGraph

from pr_agent.adapters.postgres.checkpointer import open_checkpointer


def test_postgres_checkpointer_resumes_messages_in_same_thread() -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is needed for the Postgres integration test")

    thread_id = f"test/repo#{uuid4().hex}"
    builder = StateGraph(MessagesState)
    builder.add_node("reply", lambda state: {"messages": [AIMessage(content="ack")]})
    builder.add_edge("__start__", "reply")
    graph_config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    first_input: MessagesState = {"messages": [HumanMessage(content="first")]}
    second_input: MessagesState = {"messages": [HumanMessage(content="second")]}

    with open_checkpointer(database_url) as checkpointer:
        graph = builder.compile(checkpointer=checkpointer)
        try:
            graph.invoke(first_input, graph_config)
            result = graph.invoke(second_input, graph_config)
            assert len(result["messages"]) == 4
        finally:
            checkpointer.delete_thread(thread_id)
