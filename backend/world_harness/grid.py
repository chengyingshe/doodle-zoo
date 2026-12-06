"""Movement and arrival iteration independent of host action policy."""


def arrived_routes(snapshot, agents, moving_ids, advance_movement):
    for agent_id in moving_ids:
        own, agent = snapshot.get(str(agent_id)), agents.get(agent_id)
        if not own or not agent or not advance_movement(own):
            continue
        yield agent_id, own, agent
