"""Vary the rank of the primary proposal at a fixed read budget."""

from service import Server


class RankShift(Server):
    def __init__(self, q, fault, w, b):
        self.middle = fault == "middle"
        super().__init__(q, "primary" if self.middle else fault, "asc", w, "wide")
        self.left = b

    def call(self, op, args):
        response = super().call(op, args)
        if self.middle and op == "offer" and args["side"] == "A":
            # Bind the issued token to the same version as the returned proposal.
            rank = len(self.good) // 2 + 1
            version = self.good[-rank]
            self.issued[response["token"]] = version
            response["v"] = version
            response["eligible"] = self.flags[version]
        return response
