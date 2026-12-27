"""Backend functions the agents may call, wrapped as LangChain tools.

Architecture rule 1: tools are ordinary backend functions. The model only proposes a
call; the backend validates every argument and decides what the caller may see.
"""
