// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

/// @notice Minimal EIP-7702 delegated-code batcher for the AILENE owner EOA.
/// @dev Code executes in the owner's account context. Only a direct self-call from
///      the EOA can enter executeBatch; external callers and re-entrant contracts fail.
contract Ailene7702Batcher {
    struct Call {
        address target;
        uint256 value;
        bytes data;
    }

    error OnlySelf();
    error EmptyBatch();
    error BatchTooLarge();
    error SelfTargetForbidden();
    error CallFailed(uint256 index, bytes reason);

    function executeBatch(Call[] calldata calls) external payable returns (bytes[] memory results) {
        if (msg.sender != address(this)) revert OnlySelf();
        uint256 length = calls.length;
        if (length == 0) revert EmptyBatch();
        if (length > 8) revert BatchTooLarge();

        results = new bytes[](length);
        for (uint256 i = 0; i < length; ++i) {
            Call calldata item = calls[i];
            if (item.target == address(0) || item.target == address(this)) {
                revert SelfTargetForbidden();
            }
            (bool ok, bytes memory result) = item.target.call{value: item.value}(item.data);
            if (!ok) revert CallFailed(i, result);
            results[i] = result;
        }
    }
}
