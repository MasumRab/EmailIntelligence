"""
Unit tests for the enhanced workflow engine.
Tests all the new functionality implemented for workflow engine enhancement.
"""

import os
import sys

# Add the project root to the path to import correctly
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.core.workflow_engine import Node, Workflow, WorkflowRunner


def test_topological_sort():
    """Test the topological sorting of nodes"""

    def dummy_operation(x):
        return x

    # Create nodes
    node_a = Node("A", "Node A", dummy_operation, ["input"], ["output"])
    node_b = Node("B", "Node B", dummy_operation, ["input"], ["output"])
    node_c = Node("C", "Node C", dummy_operation, ["input"], ["output"])

    # Create connections: A -> B -> C
    connections = [
        {"from": {"node_id": "A", "output": "output"}, "to": {"node_id": "B", "input": "input"}},
        {"from": {"node_id": "B", "output": "output"}, "to": {"node_id": "C", "input": "input"}},
    ]

    workflow = Workflow("test_workflow", {"A": node_a, "B": node_b, "C": node_c}, connections)

    # Check the execution order
    execution_order = workflow.get_execution_order()
    assert execution_order == ["A", "B", "C"], f"Expected ['A', 'B', 'C'], got {execution_order}"


def test_workflow_validation():
    """Test workflow validation functionality"""

    def dummy_operation(x):
        return x

    # Create nodes
    node_a = Node("A", "Node A", dummy_operation, ["input"], ["output"])
    node_b = Node("B", "Node B", dummy_operation, ["input"], ["output"])

    # Create connections
    connections = [
        {"from": {"node_id": "A", "output": "output"}, "to": {"node_id": "B", "input": "input"}},
    ]

    workflow = Workflow("test_workflow", {"A": node_a, "B": node_b}, connections)

    # Validate the workflow
    is_valid, errors = workflow.validate()
    assert is_valid, f"Workflow should be valid, but got errors: {errors}"

    # Test with invalid connection
    invalid_connections = [
        {
            "from": {"node_id": "NONEXISTENT", "output": "output"},
            "to": {"node_id": "B", "input": "input"},
        },
    ]
    invalid_workflow = Workflow("invalid_workflow", {"A": node_a, "B": node_b}, invalid_connections)

    is_valid, errors = invalid_workflow.validate()
    assert not is_valid, f"Workflow should be invalid, but validation passed"  # noqa: F541
    assert len(errors) > 0, "Should have validation errors"


def test_conditional_execution():
    """Test conditional execution of nodes"""

    def dummy_operation(x):
        return x + 1

    # Create a node with a conditional expression
    node_a = Node("A", "Node A", dummy_operation, ["input"], ["output"])
    node_b = Node(
        "B", "Node B", dummy_operation, ["input"], ["output"], conditional_expression="value > 5"
    )

    connections = [
        {"from": {"node_id": "A", "output": "output"}, "to": {"node_id": "B", "input": "input"}},
    ]

    workflow = Workflow("conditional_workflow", {"A": node_a, "B": node_b}, connections)
    runner = WorkflowRunner(workflow)

    # Run with initial context that meets the condition
    result1 = runner.run({"input": 6, "value": 6})  # This should execute both nodes
    assert result1["success"] is True
    assert "B" in result1["results"]  # Node B should be executed

    # Run with initial context that doesn't meet the condition
    result2 = runner.run({"input": 2, "value": 2})  # This should skip node B
    assert result2["success"] is True
    # Node B should not be in results since it was skipped based on condition


def test_error_handling_and_recovery():
    """Test error handling and recovery mechanisms"""

    def good_operation(x):
        return x + 1

    def failing_operation(x):
        raise Exception("Node failed intentionally")

    # Create nodes
    node_a = Node("A", "Node A", good_operation, ["input"], ["output"])
    node_b = Node(
        "B", "Node B", failing_operation, ["input"], ["output"], failure_strategy="continue"
    )
    node_c = Node("C", "Node C", good_operation, ["input"], ["output"])

    connections = [
        {"from": {"node_id": "A", "output": "output"}, "to": {"node_id": "B", "input": "input"}},
        {"from": {"node_id": "B", "output": "output"}, "to": {"node_id": "C", "input": "input"}},
    ]

    workflow = Workflow(
        "error_handling_workflow", {"A": node_a, "B": node_b, "C": node_c}, connections
    )
    runner = WorkflowRunner(workflow, max_retries=2)

    # Run the workflow - node B will fail, but should continue
    result = runner.run({"input": 5})
    assert result["success"] is True  # Overall success despite node B failure
    assert result["stats"]["nodes_failed"] == 1  # Node B should have failed
    assert result["stats"]["nodes_successful"] >= 1  # At least Node A should succeed


def test_memory_optimization():
    """Test memory optimization feature"""

    def dummy_operation(x):
        return x + 1

    # Create a linear workflow: A -> B -> C -> D
    node_a = Node("A", "Node A", dummy_operation, ["input"], ["output"])
    node_b = Node("B", "Node B", dummy_operation, ["input"], ["output"])
    node_c = Node("C", "Node C", dummy_operation, ["input"], ["output"])
    node_d = Node("D", "Node D", dummy_operation, ["input"], ["output"])

    connections = [
        {"from": {"node_id": "A", "output": "output"}, "to": {"node_id": "B", "input": "input"}},
        {"from": {"node_id": "B", "output": "output"}, "to": {"node_id": "C", "input": "input"}},
        {"from": {"node_id": "C", "output": "output"}, "to": {"node_id": "D", "input": "input"}},
    ]

    workflow = Workflow(
        "memory_opt_workflow", {"A": node_a, "B": node_b, "C": node_c, "D": node_d}, connections
    )
    runner = WorkflowRunner(workflow)

    # Run with memory optimization enabled
    result = runner.run({"input": 1}, memory_optimized=True)
    assert result["success"] is True
    assert "results" in result


def test_parallel_execution():
    """Test parallel execution of independent nodes"""

    def dummy_operation(x):
        return x + 1

    def combine_operation(x, y):
        return x + y

    # Create nodes that can run in parallel after A: A -> B, A -> C, then B,C -> D
    node_a = Node("A", "Node A", dummy_operation, ["input"], ["output"])
    node_b = Node("B", "Node B", dummy_operation, ["input"], ["output"])
    node_c = Node("C", "Node C", dummy_operation, ["input"], ["output"])
    node_d = Node("D", "Node D", combine_operation, ["input1", "input2"], ["output"])

    connections = [
        {"from": {"node_id": "A", "output": "output"}, "to": {"node_id": "B", "input": "input"}},
        {"from": {"node_id": "A", "output": "output"}, "to": {"node_id": "C", "input": "input"}},
        {"from": {"node_id": "B", "output": "output"}, "to": {"node_id": "D", "input": "input1"}},
        {"from": {"node_id": "C", "output": "output"}, "to": {"node_id": "D", "input": "input2"}},
    ]

    workflow = Workflow(
        "parallel_workflow", {"A": node_a, "B": node_b, "C": node_c, "D": node_d}, connections
    )
    runner = WorkflowRunner(workflow, max_concurrent=3)  # Allow up to 3 nodes to run in parallel

    # Run with parallel execution
    result = runner.run({"input": 1}, parallel_execution=True)
    assert result["success"] is True
    assert len(result["results"]) == 4  # All 4 nodes should have executed


def test_metrics_collection():
    """Test metrics collection functionality"""

    def dummy_operation(x):
        return x + 1

    # Create a simple workflow
    node_a = Node("A", "Node A", dummy_operation, ["input"], ["output"])
    node_b = Node("B", "Node B", dummy_operation, ["input"], ["output"])

    connections = [
        {"from": {"node_id": "A", "output": "output"}, "to": {"node_id": "B", "input": "input"}},
    ]

    workflow = Workflow("metrics_workflow", {"A": node_a, "B": node_b}, connections)
    runner = WorkflowRunner(workflow)

    # Run the workflow
    result = runner.run({"input": 1})

    # Check that metrics were collected
    stats = result["stats"]
    assert "nodes_executed" in stats
    assert "nodes_successful" in stats
    assert "total_execution_time" in stats
    assert "node_execution_times" in stats
    assert "start_time" in stats
    assert "end_time" in stats
    assert stats["nodes_executed"] == 2  # Both nodes should execute


if __name__ == "__main__":
    # Run all tests
    test_topological_sort()
    print("✓ Topological sort test passed")

    test_workflow_validation()
    print("✓ Workflow validation test passed")

    test_conditional_execution()
    print("✓ Conditional execution test passed")

    test_error_handling_and_recovery()
    print("✓ Error handling and recovery test passed")

    test_memory_optimization()
    print("✓ Memory optimization test passed")

    test_parallel_execution()
    print("✓ Parallel execution test passed")

    test_metrics_collection()
    print("✓ Metrics collection test passed")

    print("\nAll tests passed! 🎉")



def test_calculate_cleanup_schedule_equivalence():
    """Test that the optimized O(N) cleanup schedule matches the naive implementation."""
    nodes = {
        "A": Node("A", "source", lambda: "A", inputs=[], outputs=["out"]),
        "B": Node("B", "process", lambda x: x, inputs=["in"], outputs=["out"]),
        "C": Node("C", "sink", lambda x: x, inputs=["in"], outputs=[]),
        "D": Node("D", "sink2", lambda x: x, inputs=["in"], outputs=[])
    }
    connections = [
        {"from": {"node_id": "A", "output": "out"}, "to": {"node_id": "B", "input": "in"}},
        {"from": {"node_id": "B", "output": "out"}, "to": {"node_id": "C", "input": "in"}},
        {"from": {"node_id": "A", "output": "out"}, "to": {"node_id": "D", "input": "in"}}
    ]
    workflow = Workflow("test_cleanup_equiv", nodes, connections)
    runner = WorkflowRunner(workflow)
    execution_order = workflow.get_execution_order()
    
    optimized_schedule = runner._calculate_cleanup_schedule(execution_order)
    
    naive_schedule = {}
    for i, node_id in enumerate(execution_order):
        naive_schedule[node_id] = []
        for prev_node_id in execution_order[:i]:
            still_needed = False
            for subsequent_node_id in execution_order[i + 1 :]:
                for conn in runner.workflow.connections:
                    if (
                        conn["from"]["node_id"] == prev_node_id
                        and conn["to"]["node_id"] == subsequent_node_id
                    ):
                        still_needed = True
                        break
                if still_needed:
                    break
            if not still_needed:
                naive_schedule[node_id].append(prev_node_id)
                
    assert set(optimized_schedule.keys()) == set(naive_schedule.keys())
    for k in optimized_schedule:
        assert set(optimized_schedule[k]) == set(naive_schedule[k])


def test_calculate_cleanup_schedule_equivalence_randomized():
    import random
    
    # 200 random DAGs
    random.seed(42)
    for _ in range(200):
        n = random.randint(1, 6)
        
        # Build random DAG without networkx
        edges = []
        for u in range(n):
            for v in range(u + 1, n):
                if random.random() < 0.35:
                    edges.append((u, v))
        
        nodes = {str(i): Node(str(i), "dummy", lambda: None, inputs=["in"], outputs=["out"]) for i in range(n)}
        connections = [{"from": {"node_id": str(u), "output": "out"}, "to": {"node_id": str(v), "input": "in"}} for u, v in edges]

        
        workflow = Workflow("rand_workflow", nodes, connections)
        runner = WorkflowRunner(workflow)
        execution_order = workflow.get_execution_order()
        
        optimized = runner._calculate_cleanup_schedule(execution_order)
        
        naive = {}
        for i, node_id in enumerate(execution_order):
            naive[node_id] = []
            for prev_node_id in execution_order[:i]:
                still_needed = False
                for subsequent_node_id in execution_order[i + 1 :]:
                    for conn in runner.workflow.connections:
                        if (
                            conn["from"]["node_id"] == prev_node_id
                            and conn["to"]["node_id"] == subsequent_node_id
                        ):
                            still_needed = True
                            break
                    if still_needed:
                        break
                if not still_needed:
                    naive[node_id].append(prev_node_id)
                    
        assert set(optimized.keys()) == set(naive.keys())
        for k in optimized:
            assert set(optimized[k]) == set(naive[k])
