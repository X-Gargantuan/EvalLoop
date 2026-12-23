"""Baseline entry point. Clone this version before changing its implementation."""
from tau2.agent.llm_agent import create_llm_agent


def create_agent(tools, domain_policy, **kwargs):
    """Create a fresh ordinary customer-service agent for every trial."""
    return create_llm_agent(tools, domain_policy, **kwargs)
