"""
BWB (Broken Wing Butterfly) strategy validation and construction module.
"""

from typing import List, Dict, Optional
from dataclasses import dataclass
import math
import pandas as pd


@dataclass
class BWBPosition:
    """Represents a single BWB position with all strikes and metrics."""
    
    ticker: str
    expiry: str
    dte: int
    k1: float
    k2: float
    k3: float
    wing_left: float
    wing_right: float
    credit: float
    max_profit: float
    max_loss: float
    score: float
    
    def to_dict(self) -> Dict:
        """Convert position to dictionary for DataFrame creation."""
        return {
            "ticker": self.ticker,
            "expiry": self.expiry,
            "dte": self.dte,
            "k1": self.k1,
            "k2": self.k2,
            "k3": self.k3,
            "wing_left": self.wing_left,
            "wing_right": self.wing_right,
            "credit": self.credit,
            "max_profit": self.max_profit,
            "max_loss": self.max_loss,
            "score": self.score
        }


class BWBValidator:
    """Validates BWB strategy constraints."""
    
    def __init__(
        self,
        min_dte: int = 1,
        max_dte: int = 10,
        min_delta: float = 0.20,
        max_delta: float = 0.35,
        min_credit: float = 0.50,
        require_broken_upper_wing: bool = True
    ):
        """
        Initialize validator with strategy constraints.
        
        Args:
            min_dte: Minimum days to expiration
            max_dte: Maximum days to expiration
            min_delta: Minimum delta for short strike
            max_delta: Maximum delta for short strike
            min_credit: Minimum net credit required
            require_broken_upper_wing: If True, require wider upper wing
                (K3-K2 > K2-K1), the classic call credit BWB shape
        """
        self.min_dte = min_dte
        self.max_dte = max_dte
        self.min_delta = min_delta
        self.max_delta = max_delta
        self.min_credit = min_credit
        self.require_broken_upper_wing = require_broken_upper_wing
    
    def is_valid_dte(self, dte: int) -> bool:
        """Check if DTE is within valid range."""
        return self.min_dte <= dte <= self.max_dte
    
    def is_valid_delta(self, delta: float) -> bool:
        """Check if delta is within valid range."""
        return self.min_delta <= delta <= self.max_delta
    
    def is_asymmetric(self, k1: float, k2: float, k3: float) -> bool:
        """Check if wings are asymmetric."""
        wing_left = k2 - k1
        wing_right = k3 - k2
        return abs(wing_left - wing_right) > 0.001
    
    def is_valid_wing_structure(self, k1: float, k2: float, k3: float) -> bool:
        """
        Check wing structure for a call BWB.
        
        Classic credit call BWBs break the upper wing (right > left).
        """
        wing_left = k2 - k1
        wing_right = k3 - k2
        if abs(wing_left - wing_right) <= 0.001:
            return False
        if self.require_broken_upper_wing:
            return wing_right > wing_left
        return True
    
    def is_valid_credit(self, credit: float) -> bool:
        """Check if credit meets minimum requirement."""
        return credit >= self.min_credit


class BWBCalculator:
    """Calculates BWB position metrics."""
    
    @staticmethod
    def calculate_credit(
        ask_k1: float,
        bid_k2: float,
        ask_k3: float
    ) -> float:
        """
        Calculate net credit received.
        
        Args:
            ask_k1: Ask price for long call at K1 (you pay ask when buying)
            bid_k2: Bid price for short calls at K2 (you receive bid when selling)
            ask_k3: Ask price for long call at K3 (you pay ask when buying)
            
        Returns:
            Net credit received (positive = credit, negative = debit)
        """
        return (2 * bid_k2) - ask_k1 - ask_k3
    
    @staticmethod
    def calculate_max_profit(credit: float, wing_left: float) -> float:
        """
        Calculate maximum profit.
        
        Max profit occurs at K2 where the long K1 call has intrinsic value
        equal to the left wing width.
        
        Args:
            credit: Net credit received
            wing_left: Width of left wing (K2 - K1)
            
        Returns:
            Maximum profit in dollars
        """
        return (credit + wing_left) * 100
    
    @staticmethod
    def calculate_max_loss(
        wing_left: float,
        wing_right: float,
        credit: float
    ) -> float:
        """
        Calculate maximum loss.
        
        For call BWB, max loss occurs above K3 when right wing > left wing,
        or below K1 for debit positions.
        
        Args:
            wing_left: Width of left wing (K2 - K1)
            wing_right: Width of right wing (K3 - K2)
            credit: Net credit received
            
        Returns:
            Maximum loss in dollars (always >= 0)
        """
        upside_loss = (wing_right - wing_left - credit) * 100
        downside_loss = -credit * 100 if credit < 0 else 0
        return max(0.0, upside_loss, downside_loss)
    
    @staticmethod
    def calculate_score(max_profit: float, max_loss: float) -> float:
        """
        Risk/reward score. Higher is better.
        
        Zero (or negative) max loss ranks above any finite risk trade.
        """
        if max_loss <= 0:
            return math.inf
        return (max_profit / max_loss) * 100


class BWBConstructor:
    """Constructs and validates BWB positions from options chain."""
    
    def __init__(self, validator: Optional[BWBValidator] = None):
        """
        Initialize constructor with validator.
        
        Args:
            validator: BWBValidator instance (creates default if None)
        """
        self.validator = validator or BWBValidator()
        self.calculator = BWBCalculator()
    
    def _index_by_strike(self, chain: pd.DataFrame) -> Dict[float, pd.Series]:
        """Build a strike -> first matching row map for O(1) lookup."""
        indexed: Dict[float, pd.Series] = {}
        for _, row in chain.iterrows():
            strike = float(row["strike"])
            if strike not in indexed:
                indexed[strike] = row
        return indexed
    
    def _get_strike_data(
        self,
        chain: pd.DataFrame,
        strike: float
    ) -> Optional[pd.Series]:
        """
        Get option data for a specific strike.
        
        Args:
            chain: Options chain DataFrame
            strike: Strike price to find
            
        Returns:
            Series with option data or None if not found
        """
        matches = chain[chain["strike"] == strike]
        if len(matches) == 0:
            return None
        return matches.iloc[0]
    
    def _build_position_from_opts(
        self,
        opt_k1: pd.Series,
        opt_k2: pd.Series,
        opt_k3: pd.Series,
        k1: float,
        k2: float,
        k3: float
    ) -> Optional[BWBPosition]:
        """Build a BWB position from three pre-fetched option rows."""
        dte = int(opt_k2["dte"])
        if not self.validator.is_valid_dte(dte):
            return None
        
        if not self.validator.is_valid_delta(float(opt_k2["delta"])):
            return None
        
        if not self.validator.is_valid_wing_structure(k1, k2, k3):
            return None
        
        credit = self.calculator.calculate_credit(
            float(opt_k1["ask"]),
            float(opt_k2["bid"]),
            float(opt_k3["ask"])
        )
        
        if not self.validator.is_valid_credit(credit):
            return None
        
        wing_left = k2 - k1
        wing_right = k3 - k2
        
        max_profit = self.calculator.calculate_max_profit(credit, wing_left)
        max_loss = self.calculator.calculate_max_loss(wing_left, wing_right, credit)
        score = self.calculator.calculate_score(max_profit, max_loss)
        score_out = score if math.isinf(score) else round(score, 4)
        
        return BWBPosition(
            ticker=str(opt_k2["symbol"]),
            expiry=str(opt_k2["expiry"]),
            dte=dte,
            k1=k1,
            k2=k2,
            k3=k3,
            wing_left=wing_left,
            wing_right=wing_right,
            credit=round(credit, 2),
            max_profit=round(max_profit, 2),
            max_loss=round(max_loss, 2),
            score=score_out
        )
    
    def _build_position(
        self,
        chain: pd.DataFrame,
        k1: float,
        k2: float,
        k3: float
    ) -> Optional[BWBPosition]:
        """
        Build a BWB position from three strikes.
        
        Args:
            chain: Options chain DataFrame
            k1: Long call strike 1
            k2: Short call strike
            k3: Long call strike 2
            
        Returns:
            BWBPosition if valid, None otherwise
        """
        opt_k1 = self._get_strike_data(chain, k1)
        opt_k2 = self._get_strike_data(chain, k2)
        opt_k3 = self._get_strike_data(chain, k3)
        
        if opt_k1 is None or opt_k2 is None or opt_k3 is None:
            return None
        
        return self._build_position_from_opts(opt_k1, opt_k2, opt_k3, k1, k2, k3)
    
    def find_all_combinations(
        self,
        chain: pd.DataFrame
    ) -> List[BWBPosition]:
        """
        Find all valid BWB combinations in the options chain.
        
        Args:
            chain: Options chain DataFrame (calls only)
            
        Returns:
            List of valid BWBPosition objects
        """
        if chain.empty:
            return []
        
        by_strike = self._index_by_strike(chain)
        strikes = sorted(by_strike.keys())
        
        # Pre-filter short strikes by delta and DTE to cut the O(N^3) search
        valid_k2 = []
        for strike in strikes:
            row = by_strike[strike]
            if (
                self.validator.is_valid_delta(float(row["delta"]))
                and self.validator.is_valid_dte(int(row["dte"]))
            ):
                valid_k2.append(strike)
        
        positions = []
        strike_index = {strike: idx for idx, strike in enumerate(strikes)}
        
        for k2 in valid_k2:
            j = strike_index[k2]
            opt_k2 = by_strike[k2]
            for i in range(j):
                k1 = strikes[i]
                wing_left = k2 - k1
                opt_k1 = by_strike[k1]
                for k3 in strikes[j + 1:]:
                    wing_right = k3 - k2
                    if self.validator.require_broken_upper_wing:
                        if wing_right <= wing_left:
                            continue
                    elif abs(wing_left - wing_right) <= 0.001:
                        continue
                    
                    position = self._build_position_from_opts(
                        opt_k1, opt_k2, by_strike[k3], k1, k2, k3
                    )
                    if position is not None:
                        positions.append(position)
        
        return positions