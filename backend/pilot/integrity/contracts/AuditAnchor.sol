// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

/// @title AuditAnchor — anclaje de raíces Merkle del piloto LegalTechGov
/// @notice Solo registra la raíz Merkle de un lote de evidencias y metadatos
///         mínimos. Nunca recibe documentos, nombres, números de causa ni
///         texto de decisiones (invariantes 4 y 5 de la arquitectura).
contract AuditAnchor {
    struct Anchor {
        bytes32 root;
        uint64 recordCount;
        uint64 anchoredAt;
        address submitter;
    }

    address public immutable owner;
    mapping(address => bool) public writers;
    mapping(bytes32 => Anchor) private anchors;

    event RootAnchored(bytes32 indexed batchId, bytes32 root, uint64 recordCount, address submitter);
    event WriterChanged(address indexed writer, bool allowed);

    error NotOwner();
    error NotWriter();
    error AlreadyAnchored(bytes32 batchId);
    error EmptyRoot();

    constructor() {
        owner = msg.sender;
        writers[msg.sender] = true;
        emit WriterChanged(msg.sender, true);
    }

    function setWriter(address writer, bool allowed) external {
        if (msg.sender != owner) revert NotOwner();
        writers[writer] = allowed;
        emit WriterChanged(writer, allowed);
    }

    /// @notice Registra una raíz. Un lote no puede reescribirse (append-only).
    function registerRoot(bytes32 batchId, bytes32 root, uint64 recordCount) external {
        if (!writers[msg.sender]) revert NotWriter();
        if (root == bytes32(0)) revert EmptyRoot();
        if (anchors[batchId].anchoredAt != 0) revert AlreadyAnchored(batchId);
        anchors[batchId] = Anchor(root, recordCount, uint64(block.timestamp), msg.sender);
        emit RootAnchored(batchId, root, recordCount, msg.sender);
    }

    function getRoot(bytes32 batchId)
        external
        view
        returns (bytes32 root, uint64 recordCount, uint64 anchoredAt, address submitter)
    {
        Anchor memory a = anchors[batchId];
        return (a.root, a.recordCount, a.anchoredAt, a.submitter);
    }

    function verifyRoot(bytes32 batchId, bytes32 root) external view returns (bool) {
        return anchors[batchId].anchoredAt != 0 && anchors[batchId].root == root;
    }
}
