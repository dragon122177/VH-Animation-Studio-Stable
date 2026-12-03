"""Typed failures shared by VH interfaces and operations."""

class VHError(Exception):
    """An actionable problem suitable for displaying to a user."""

class GameNotFound(VHError):
    pass

class GameRunning(VHError):
    pass

class AssetMissing(VHError):
    pass

class NotOurs(VHError):
    """The operation has no matching VH history record."""

class CardNotFound(VHError):
    pass

class Ambiguous(VHError):
    def __init__(self, query, candidates):
        # Snapshot candidates so later catalog refreshes cannot change this diagnostic.
        self.candidates = list(candidates)
        self.query = query
        message = f'"{self.query}" matches {len(self.candidates)} cards, pick one by ID'
        super().__init__(message)
