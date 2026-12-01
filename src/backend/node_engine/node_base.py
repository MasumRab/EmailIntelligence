"""
DEPRECATED: This module is part of the deprecated `backend` package.
It will be removed in a future release.

Base classes for the node-based workflow system.

This module defines the foundational classes for creating and managing
node-based workflows in the Email Intelligence Platform.
"""

import logging
import uuid
from abc import ABC, abstractmethod
from enum import Enum
from typing import Any, Dict, List, Optional, Union

try:
    import networkx as nx

    NETWORKX_AVAILABLE = True
except ImportError:
    NETWORKX_AVAILABLE = False
    nx = None


_UNSET = object()

class DataType(Enum):
    """Enum for supported data types in node connections."""

    EMAIL = "email"
    EMAIL_LIST = "email_list"
    TEXT = "text"
    JSON = "json"
    BOOLEAN = "boolean"
    NUMBER = "number"
    STRING = "string"
    OBJECT = "object"
    LIST = "list"
    DICT = "dict"
    ANY = "any"  # For dynamic typing when specific type is not known


class GenericType:
    """Represents a generic type with type parameters (e.g., List[String])."""

    def __init__(
        self,
        base_type: DataType,
        type_parameters: List[Union[DataType, "GenericType"]],
    ):
        self.base_type = base_type
        self.type_parameters = type_parameters

    def __repr__(self):
        params = [
            p.value if isinstance(p, DataType) else str(p) for p in self.type_parameters
        ]
        return f"{self.base_type.value}[{', '.join(params)}]"

    def __eq__(self, other):
        if not isinstance(other, GenericType):
            return False
        return (
            self.base_type == other.base_type
            and self.type_parameters == other.type_parameters
        )




class SecurityContext:
    """Security context for node execution."""

    def __init__(
        self,
        user_id: Optional[str] = None,
        permissions: Optional[List[str]] = None,
        resource_limits: Optional[Dict[str, Any]] = None,
    ):
        self.user_id = user_id
        self.permissions = permissions or []
        self.resource_limits = resource_limits or {}
        self.execution_start_time = None
        self.audit_trail: List[Dict[str, Any]] = []


class NodePort:
    """Defines an input or output port for a node.

    If `required=False`, `default_value` can optionally provide a default when omitted.
    """

    def __init__(
        self,
        name: str,
        data_type: Union[DataType, GenericType, List[Union[DataType, GenericType]]],
        required: bool = True,
        description: str = "",
        *,
        default_value: Any = _UNSET,
    ):
        self.name = name
        if isinstance(data_type, list):
            self.data_type = DataType.ANY  # Default for UI/primary type
            self.allowed_types = data_type
        else:
            self.data_type = data_type
            self.allowed_types = [data_type]
        self.required = required
        self.description = description
        self.default_value = default_value
        if self.required and self.default_value is not _UNSET:
            raise ValueError(f"required port '{self.name}' cannot declare a default_value; set required=False or remove the default")

    def __repr__(self):
        def_val_str = "<unset>" if self.default_value is _UNSET else repr(self.default_value)
        return f"NodePort(name='{self.name}', data_type={self.data_type}, allowed_types={self.allowed_types}, required={self.required}, default_value={def_val_str})"


class Connection:
    """Represents a connection between two nodes."""

    def __init__(
        self, source_node_id: str, source_port: str, target_node_id: str, target_port: str
    ):
        self.source_node_id = source_node_id
        self.source_port = source_port
        self.target_node_id = target_node_id
        self.target_port = target_port

    def __repr__(self):
        return (
            f"Connection({self.source_node_id}.{self.source_port} -> "
            f"{self.target_node_id}.{self.target_port})"
        )


class ExecutionContext:
    """Maintains execution context during workflow execution."""

    def __init__(self, security_context: Optional[SecurityContext] = None):
        self.node_outputs: Dict[str, Dict[str, Any]] = {}
        self.shared_state: Dict[str, Any] = {}
        self.execution_path: List[str] = []
        self.errors: List[Dict[str, Any]] = []
        self.metadata: Dict[str, Any] = {}
        self.security_context = security_context

    def set_node_output(self, node_id: str, output: Dict[str, Any]):
        """Store the output of a node."""
        self.node_outputs[node_id] = output

    def get_node_output(self, node_id: str, port_name: str) -> Optional[Any]:
        """Get the output of a specific node's port."""
        node_output = self.node_outputs.get(node_id)
        if node_output:
            return node_output.get(port_name)
        return None

    def add_error(self, node_id: str, error: str, details: Optional[Dict[str, Any]] = None):
        """Add an error to the execution context."""
        error_info = {
            "node_id": node_id,
            "error": error,
            "timestamp": str(self.metadata.get("start_time")),
            "details": details or {},
        }
        self.errors.append(error_info)


class BaseNode(ABC):
    """Abstract base class for all nodes in the workflow system."""

    def __init__(self, node_id: Optional[str] = None, name: Optional[str] = None, description: str = ""):
        self.node_id = node_id or str(uuid.uuid4())
        self.name = name or self.__class__.__name__
        self.description = description
        self.input_ports: List[NodePort] = []
        self.output_ports: List[NodePort] = []
        self.inputs: Dict[str, Any] = {}
        self.outputs: Dict[str, Any] = {}
        self.logger = logging.getLogger(f"{self.__class__.__module__}.{self.__class__.__name__}")
        self._parent_workflow_id: Optional[str] = None

    @abstractmethod
    async def execute(self, context: ExecutionContext) -> Dict[str, Any]:
        """
        Execute the node's primary function.

        Args:
            context: The execution context containing shared state and node outputs

        Returns:
            Dictionary containing the node's output values
        """
        pass

    def validate_inputs(self) -> Dict[str, Any]:
        """
        Validate that all required inputs are present and correct type.

        Returns:
            Dictionary with 'valid' flag and list of errors if any
        """
        errors = []

        # Check required inputs
        for port in self.input_ports:
            if port.required and port.name not in self.inputs:
                errors.append(f"Required input '{port.name}' is missing")

        # Type validation would go here if we implement it
        # For now, we rely on run-time type checking

        return {"valid": len(errors) == 0, "errors": errors}

    def _apply_input_defaults(self):
        """Apply default values to optional input ports if they are not already set."""
        for port in self.input_ports:
            if port.default_value is not _UNSET and port.name not in self.inputs:
                self.inputs[port.name] = port.default_value

    def set_input(self, port_name: str, value: Any):
        """Set an input value for the node."""
        self.inputs[port_name] = value

    def set_inputs(self, inputs: Dict[str, Any]):
        """Set multiple input values at once."""
        self._apply_input_defaults()
        self.inputs.update(inputs)

    def get_node_info(self) -> Dict[str, Any]:
        """Get information about the node for UI display."""
        return {
            "node_id": self.node_id,
            "name": self.name,
            "description": self.description,
            "type": self.__class__.__name__,
            "input_ports": [
                {
                    "name": port.name,
                    "type": port.data_type.value,
                    "allowed_types": [t.value if isinstance(t, DataType) else str(t) for t in port.allowed_types],
                    "required": port.required,
                    "description": port.description,
                }
                for port in self.input_ports
            ],
            "output_ports": [
                {
                    "name": port.name,
                    "type": port.data_type.value,
                    "allowed_types": [t.value if isinstance(t, DataType) else str(t) for t in port.allowed_types],
                    "required": port.required,  # All outputs are required by definition
                    "description": port.description,
                }
                for port in self.output_ports
            ],
        }

    def set_parent_workflow(self, workflow_id: str):
        """Set the parent workflow ID for this node."""
        self._parent_workflow_id = workflow_id

    def __repr__(self):
        return f"{self.__class__.__name__}(id={self.node_id})"


class Workflow:
    """Represents a complete workflow of connected nodes."""

    def __init__(self, workflow_id: Optional[str] = None, name: str = "", description: str = ""):
        self.workflow_id = workflow_id or str(uuid.uuid4())
        self.name = name
        self.description = description
        self.nodes: Dict[str, BaseNode] = {}
        self.connections: List[Connection] = []
        self.logger = logging.getLogger(f"{self.__class__.__module__}.{self.__class__.__name__}")

    def add_node(self, node: BaseNode):
        """Add a node to the workflow."""
        node.set_parent_workflow(self.workflow_id)
        self.nodes[node.node_id] = node

    def remove_node(self, node_id: str):
        """Remove a node from the workflow."""
        if node_id in self.nodes:
            del self.nodes[node_id]
            # Remove any connections to/from this node
            self.connections = [
                conn
                for conn in self.connections
                if conn.source_node_id != node_id and conn.target_node_id != node_id
            ]

    def add_connection(self, connection: Connection):
        """Add a connection between nodes."""
        # Validate that the nodes exist in the workflow
        if connection.source_node_id not in self.nodes:
            raise ValueError(f"Source node {connection.source_node_id} does not exist in workflow")
        if connection.target_node_id not in self.nodes:
            raise ValueError(f"Target node {connection.target_node_id} does not exist in workflow")

        # Validate the ports exist on the respective nodes
        source_node = self.nodes[connection.source_node_id]
        target_node = self.nodes[connection.target_node_id]

        source_port_exists = any(p.name == connection.source_port for p in source_node.output_ports)
        if not source_port_exists:
            raise ValueError(
                f"Source port {connection.source_port} does not exist on node "
                f"{connection.source_node_id}"
            )

        target_port_exists = any(p.name == connection.target_port for p in target_node.input_ports)
        if not target_port_exists:
            raise ValueError(
                f"Target port {connection.target_port} does not exist on node "
                f"{connection.target_node_id}"
            )

        self.connections.append(connection)

    def get_connections_for_node(self, node_id: str) -> List[Connection]:
        """Get all connections involving a specific node."""
        return [
            conn
            for conn in self.connections
            if conn.source_node_id == node_id or conn.target_node_id == node_id
        ]

    def get_upstream_nodes(self, node_id: str) -> List[str]:
        """Get all nodes that provide input to the specified node."""
        upstream = []
        for conn in self.connections:
            if conn.target_node_id == node_id:
                upstream.append(conn.source_node_id)
        return upstream

    def get_downstream_nodes(self, node_id: str) -> List[str]:
        """Get all nodes that receive input from the specified node."""
        downstream = []
        for conn in self.connections:
            if conn.source_node_id == node_id:
                downstream.append(conn.target_node_id)
        return downstream

    def get_execution_order(self) -> List[str]:
        """Calculate the execution order of nodes using NetworkX topological sort."""
        if NETWORKX_AVAILABLE and nx:
            return self._get_execution_order_networkx()
        else:
            return self._get_execution_order_manual()

    def _get_execution_order_networkx(self) -> List[str]:
        """Calculate execution order using NetworkX for better performance and cycle detection."""
        # Create directed graph
        graph = nx.DiGraph()

        # Add all nodes
        for node_id in self.nodes.keys():
            graph.add_node(node_id)

        # Add edges (dependencies: target depends on source)
        for conn in self.connections:
            graph.add_edge(conn.source_node_id, conn.target_node_id)

        try:
            # Perform topological sort
            return list(nx.topological_sort(graph))
        except nx.NetworkXError as e:
            if "cycle" in str(e).lower():
                raise ValueError("Workflow has circular dependencies") from e
            else:
                raise

    def _get_execution_order_manual(self) -> List[str]:
        """Fallback manual topological sort implementation."""
        # Build adjacency list of dependencies
        dependencies: Dict[str, List[str]] = {node_id: [] for node_id in self.nodes.keys()}

        for conn in self.connections:
            dependencies[conn.target_node_id].append(conn.source_node_id)

        # Topological sort using DFS
        result = []
        visited = set()
        temp_visited = set()

        def visit(node_id):
            if node_id in temp_visited:
                raise ValueError("Workflow has circular dependencies")
            if node_id not in visited:
                temp_visited.add(node_id)
                for dep in dependencies[node_id]:
                    visit(dep)
                temp_visited.remove(node_id)
                visited.add(node_id)
                result.append(node_id)

        for node_id in self.nodes.keys():
            if node_id not in visited:
                visit(node_id)

        return result

    def __repr__(self):
        return (
            f"Workflow(name={self.name}, nodes={len(self.nodes)}"
            f", connections={len(self.connections)})"
        )
