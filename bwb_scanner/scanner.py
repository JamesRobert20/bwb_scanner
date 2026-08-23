"""
Main BWB scanner module that orchestrates the scanning process.
"""

from typing import Optional, Union
from pathlib import Path
import pandas as pd
from .data_loader import OptionsChainLoader
from .strategy import BWBConstructor, BWBValidator


class BWBScanner:
    """
    Main scanner class that coordinates data loading, 
    BWB construction, and result generation.
    """
    
    def __init__(
        self,
        csv_path: Optional[Union[str, Path]] = None,
        validator: Optional[BWBValidator] = None,
        chain_data: Optional[pd.DataFrame] = None
    ):
        """
        Initialize scanner with a CSV path and/or in-memory chain data.
        
        Args:
            csv_path: Path to options chain CSV file
            validator: Optional BWBValidator instance
            chain_data: Optional pre-loaded options chain DataFrame
        """
        if csv_path is None and chain_data is None:
            raise ValueError("Provide csv_path or chain_data")
        
        self.loader = OptionsChainLoader(csv_path) if csv_path is not None else None
        self.constructor = BWBConstructor(validator)
        self.chain_data: Optional[pd.DataFrame] = (
            chain_data.copy() if chain_data is not None else None
        )
    
    @classmethod
    def from_dataframe(
        cls,
        chain_data: pd.DataFrame,
        validator: Optional[BWBValidator] = None
    ) -> "BWBScanner":
        """Create a scanner from an in-memory options chain."""
        return cls(validator=validator, chain_data=chain_data)
    
    def load_data(self) -> None:
        """Load and validate options chain data from CSV."""
        if self.loader is None:
            raise RuntimeError("No CSV path configured; chain_data was provided directly")
        self.chain_data = self.loader.load()
    
    def _ensure_data(self) -> pd.DataFrame:
        if self.chain_data is None:
            self.load_data()
        assert self.chain_data is not None
        return self.chain_data
    
    def _filter_ticker_expiry(
        self,
        df: pd.DataFrame,
        ticker: str,
        expiry: str
    ) -> pd.DataFrame:
        if self.loader is not None:
            return self.loader.filter_by_ticker_and_expiry(df, ticker, expiry)
        return OptionsChainLoader.filter_by_ticker_and_expiry(df, ticker, expiry)
    
    def _filter_calls(self, df: pd.DataFrame) -> pd.DataFrame:
        if self.loader is not None:
            return self.loader.filter_calls_only(df)
        return OptionsChainLoader.filter_calls_only(df)
    
    def scan(
        self,
        ticker: str,
        expiry: str
    ) -> pd.DataFrame:
        """
        Scan for valid BWB positions for a given ticker and expiry.
        
        Args:
            ticker: Ticker symbol to scan
            expiry: Expiry date to scan
            
        Returns:
            DataFrame with valid BWB positions sorted by score (best first)
        """
        chain_data = self._ensure_data()
        
        filtered_chain = self._filter_ticker_expiry(chain_data, ticker, expiry)
        
        if filtered_chain.empty:
            return self._create_empty_result()
        
        calls_chain = self._filter_calls(filtered_chain)
        
        if calls_chain.empty:
            return self._create_empty_result()
        
        positions = self.constructor.find_all_combinations(calls_chain)
        
        if not positions:
            return self._create_empty_result()
        
        results_df = pd.DataFrame([pos.to_dict() for pos in positions])
        results_df = results_df.sort_values("score", ascending=False)
        results_df = results_df.reset_index(drop=True)
        
        return results_df
    
    def scan_all_expiries(self, ticker: str) -> pd.DataFrame:
        """
        Scan for valid BWB positions across all expiries for a ticker.
        
        Args:
            ticker: Ticker symbol to scan
            
        Returns:
            DataFrame with all valid BWB positions sorted by score
        """
        chain_data = self._ensure_data()
        
        ticker_data = chain_data[chain_data["symbol"] == ticker.upper()]
        
        if ticker_data.empty:
            return self._create_empty_result()
        
        expiries = ticker_data["expiry"].unique()
        
        all_results = []
        for expiry in expiries:
            expiry_results = self.scan(ticker, expiry)
            if not expiry_results.empty:
                all_results.append(expiry_results)
        
        if not all_results:
            return self._create_empty_result()
        
        combined_df = pd.concat(all_results, ignore_index=True)
        combined_df = combined_df.sort_values("score", ascending=False)
        combined_df = combined_df.reset_index(drop=True)
        
        return combined_df
    
    def _create_empty_result(self) -> pd.DataFrame:
        """Create an empty DataFrame with correct columns."""
        return pd.DataFrame(columns=[
            "ticker", "expiry", "dte", "k1", "k2", "k3",
            "wing_left", "wing_right", "credit", "max_profit",
            "max_loss", "score"
        ])
    
    def get_summary_stats(self, results: pd.DataFrame) -> dict:
        """
        Generate summary statistics for scan results.
        
        Args:
            results: DataFrame with scan results
            
        Returns:
            Dictionary with summary statistics
        """
        if results.empty:
            return {
                "total_positions": 0,
                "avg_score": 0.0,
                "avg_credit": 0.0,
                "avg_max_profit": 0.0,
                "avg_max_loss": 0.0
            }
        
        finite_scores = results["score"].replace([float("inf"), float("-inf")], pd.NA).dropna()
        avg_score = round(float(finite_scores.mean()), 4) if len(finite_scores) else float("inf")
        best_score = results["score"].max()
        worst_score = results["score"].min()
        
        return {
            "total_positions": len(results),
            "avg_score": avg_score,
            "avg_credit": round(results["credit"].mean(), 2),
            "avg_max_profit": round(results["max_profit"].mean(), 2),
            "avg_max_loss": round(results["max_loss"].mean(), 2),
            "best_score": best_score if not pd.isna(best_score) else 0.0,
            "worst_score": worst_score if not pd.isna(worst_score) else 0.0
        }
