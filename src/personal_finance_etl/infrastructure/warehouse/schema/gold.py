"""Declarative DuckDB Gold presentation layer schema definitions.

Owns
----
- Declarative DuckDB DDL statements for presentation tables in the Gold layer.
- Table schemas for tax summaries, wealth asset breakdown, core monthly facts, cashflow summaries,
  FIRE analytics, budget variance, and multi-dimensional investment analytics.

Does not own
-------------
- Execution of DDL or warehouse loading (owned by infrastructure.warehouse.gold and connection).
- Domain analytical calculation logic (owned by domain services).
- Silver layer schemas (owned by silver.py).
"""

from __future__ import annotations

GOLD_DDL = """
CREATE TABLE IF NOT EXISTS gold.tax_financial_year_summary (
    FY TEXT PRIMARY KEY,
    Total_Ledger_Income DOUBLE,
    Total_Investment_Gain_Loss DOUBLE,
    Total_Tax_Credits DOUBLE,
    Total_Estimated_Investment_Tax DOUBLE,
    Investment_Tax_Estimate_Count BIGINT,
    Investment_Tax_Estimate_Missing_Count BIGINT,
    Investment_Tax_Estimate_Complete BOOLEAN,
    Total_Estimated_Ledger_Tax DOUBLE,
    Ledger_Tax_Estimate_Count BIGINT,
    Ledger_Tax_Estimate_Missing_Count BIGINT,
    Ledger_Tax_Estimate_Complete BOOLEAN,
    Total_Event_Count BIGINT,
    Ready_Count BIGINT,
    Check_Required_Count BIGINT,
    -- Indicative Tax Exposure Summary
    Indicative_Unrealized_Tax_Liability DOUBLE,
    Indicative_Harvestable_Tax_Savings DOUBLE,
    Indicative_Net_Tax_Exposure DOUBLE,
    Total_Indicative_Tax_Liability DOUBLE,
    Indicative_Net_Tax_Payable DOUBLE,
    Total_Tax_Estimate_Complete BOOLEAN
);

CREATE TABLE IF NOT EXISTS gold.tax_income_breakdown (
    FY TEXT,
    Income_Head TEXT,
    Tax_Sub_Head TEXT,
    Source_Type TEXT,
    Event_Amount_INR DOUBLE,
    Estimated_Tax_INR DOUBLE,
    Estimated_Tax_Event_Count BIGINT,
    Estimated_Tax_Missing_Count BIGINT,
    Estimated_Tax_Complete BOOLEAN,
    Event_Count BIGINT,
    Ready_Count BIGINT,
    Check_Required_Count BIGINT
);

CREATE TABLE IF NOT EXISTS gold.tax_reconciliation (
    FY TEXT,
    Tax_Sub_Head TEXT,
    Ledger_Tax_Event_Amount DOUBLE,
    Excluded_Non_Taxable_Amount DOUBLE,
    Excluded_Non_Taxable_Event_Count BIGINT,
    Excluded_Investment_Ledger_Amount DOUBLE,
    Excluded_Investment_Ledger_Event_Count BIGINT,
    Quant_Realized_Gain_Loss DOUBLE,
    Estimated_Investment_Tax DOUBLE,
    Estimated_Tax_Event_Count BIGINT,
    Estimated_Tax_Missing_Count BIGINT,
    Estimated_Investment_Tax_Complete BOOLEAN,
    Estimated_Ledger_Tax DOUBLE,
    Ledger_Tax_Estimate_Count BIGINT,
    Ledger_Tax_Estimate_Missing_Count BIGINT,
    Estimated_Ledger_Tax_Complete BOOLEAN,
    Total_Indicative_Tax_Liability DOUBLE,
    Indicative_Net_Tax_Payable DOUBLE,
    Total_Tax_Estimate_Complete BOOLEAN,
    Tax_Credit_Amount DOUBLE,
    Tax_Event_Amount DOUBLE,
    Investment_Source_Difference_INR DOUBLE,
    Ledger_Event_Count BIGINT,
    Quant_Event_Count BIGINT,
    Tax_Credit_Event_Count BIGINT,
    Check_Required_Count BIGINT,
    PRIMARY KEY(FY, Tax_Sub_Head)
);

CREATE TABLE IF NOT EXISTS gold.wealth_asset_breakdown (
    -- Identifiers
    MONTH_START_DATE DATE,
    MONTH_END_DATE DATE,
    YEAR_MONTH TEXT,
    ASSET_SUBCATEGORY_ID TEXT,
    -- Descriptors/Classifications
    ASSET_NAME TEXT,
    ASSET_GROUP TEXT,
    CURRENCY_ID TEXT,
    Is_Liquid BOOLEAN,
    -- Position Values
    Opening_Balance DOUBLE,
    Closing_Balance DOUBLE,
    Closing_Balance_Market DOUBLE,
    All_Time_High_Balance DOUBLE,
    Liquid_Assets DOUBLE,
    Liquid_Assets_Market DOUBLE,
    -- Absolute Returns
    Closing_Asset_PnL DOUBLE,
    Closing_Forex_PnL DOUBLE,
    -- Performance Returns
    "MoM_Balance_Growth_%" DOUBLE,
    "YoY_Balance_Growth_%" DOUBLE,
    Organic_Growth_Value DOUBLE,
    "Organic_Yield_%" DOUBLE,
    -- Risk & Weights
    Drawdown_From_Peak DOUBLE,
    Investment_Contribution_Pct DOUBLE,
    Savings_to_NW_Ratio DOUBLE,
    -- Cashflow
    Income_Inflow DOUBLE,
    Cash_Income_Inflow DOUBLE,
    Non_Cash_Income_Inflow DOUBLE,
    Expense_Outflow DOUBLE,
    Core_Expense_Outflow DOUBLE,
    Cash_Expense_Outflow DOUBLE,
    Non_Cash_Expense_Outflow DOUBLE,
    Net_Transfers DOUBLE,
    Net_Cashflow_Month DOUBLE,
    Surplus_Deficit_Month DOUBLE,
    Cumulative_Net_Savings DOUBLE,
    -- Trailing Averages
    "3M_Avg_Expense" DOUBLE,
    "3M_Avg_Core_Expense" DOUBLE,
    "3M_Avg_Income" DOUBLE,
    Months_of_Runway DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.core_monthly_fact (
    -- Identifiers
    MONTH_START_DATE DATE,
    MONTH_END_DATE DATE,
    YEAR_MONTH TEXT,
    -- Descriptors/Classifications
    Months_Elapsed BIGINT,
    -- Position Values
    Total_Income DOUBLE,
    Total_Cash_Income DOUBLE,
    Total_Non_Cash_Income DOUBLE,
    Total_Expense DOUBLE,
    Total_Core_Expense DOUBLE,
    Total_Cash_Expense DOUBLE,
    Total_Non_Cash_Expense DOUBLE,
    Net_Cashflow_Month DOUBLE,
    Opening_Balance_Asset DOUBLE,
    Opening_Balance_Asset_Market DOUBLE,
    Closing_Balance_Asset DOUBLE,
    Closing_Balance_Asset_Market DOUBLE,
    Asset_Delta DOUBLE,
    Asset_Market_Delta DOUBLE,
    Total_Assets DOUBLE,
    Total_Assets_Market DOUBLE,
    Opening_Investment_Book_Value DOUBLE,
    Closing_Investment_Book_Value DOUBLE,
    Investment_Book_Value_Delta DOUBLE,
    Opening_Investment_Market_Value DOUBLE,
    Closing_Investment_Market_Value DOUBLE,
    Investment_Market_Value_Delta DOUBLE,
    Liquid_Assets DOUBLE,
    Liquid_Assets_Market DOUBLE,
    Total_Liabilities DOUBLE,
    Total_Net_Worth DOUBLE,
    Total_Net_Worth_Market DOUBLE,
    -- Local/FX Values
    Foreign_Currency_Invested_Value DOUBLE,
    Total_Foreign_Currency_Exposure DOUBLE,
    Foreign_Currency_Unrealized_PL DOUBLE,
    Foreign_Currency_Asset_PnL DOUBLE,
    Foreign_Currency_Forex_PnL DOUBLE,
    -- Absolute Returns
    Opening_Unrealized_PL DOUBLE,
    Closing_Unrealized_PL DOUBLE,
    Closing_Asset_PnL DOUBLE,
    Closing_Forex_PnL DOUBLE,
    -- Performance Returns
    Opening_Investment_XIRR DOUBLE,
    Closing_Investment_XIRR DOUBLE,
    -- Risk & Weights
    Foreign_Exposure_Pct DOUBLE,
    Foreign_Exposure_of_Investments_Pct DOUBLE,
    CPI_INDEX DOUBLE,
    INFLATION_YOY_PCT DOUBLE,
    -- Net-Worth Change Attribution
    Net_Savings_Flow DOUBLE,
    Market_Return_Flow DOUBLE,
    Attribution_Residual DOUBLE,
    -- Inflation-Adjusted Lifestyle / Real Expense Growth
    Inflation_Adjusted_Core_Expense DOUBLE,
    Real_Core_Expense_Growth_Pct DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.cashflow_expense_breakdown (
    -- Identifiers
    MONTH_START_DATE DATE,
    MONTH_END_DATE DATE,
    YEAR_MONTH TEXT,
    CATEGORY_ID TEXT,
    -- Descriptors/Classifications
    CATEGORY_NAME TEXT,
    CATEGORY_GROUPS TEXT,
    Spend_Type TEXT,
    Is_Core_Expense BOOLEAN,
    Is_Investment BOOLEAN,
    Is_Discretionary BOOLEAN,
    -- Position Values
    Total_Monthly_Spend DOUBLE,
    Cash_Spend DOUBLE,
    Non_Cash_Spend DOUBLE,
    Trailing_3M_Avg_Spend DOUBLE,
    Cumulative_YTD_Spend DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.cashflow_income_breakdown (
    -- Identifiers
    MONTH_START_DATE DATE,
    MONTH_END_DATE DATE,
    YEAR_MONTH TEXT,
    CATEGORY_ID TEXT,
    -- Descriptors/Classifications
    CATEGORY_NAME TEXT,
    CATEGORY_GROUPS TEXT,
    Is_Active_Income BOOLEAN,
    Is_Passive_Income BOOLEAN,
    Is_Dividend_Income BOOLEAN,
    Is_Interest_Income BOOLEAN,
    Is_Non_Cash_Income BOOLEAN,
    -- Position Values
    Total_Monthly_Income DOUBLE,
    Trailing_3M_Avg_Income DOUBLE,
    Cumulative_YTD_Income DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.wealth_fire_analytics (
    -- Identifiers
    MONTH_START_DATE DATE,
    MONTH_END_DATE DATE,
    YEAR_MONTH TEXT,
    -- Descriptors/Classifications
    Projected_FI_Date_P50 DATE,
    -- Position Values
    Total_Income DOUBLE,
    Total_Cash_Income DOUBLE,
    Trailing_6M_Avg_Spend DOUBLE,
    Trailing_12M_Avg_Spend DOUBLE,
    Trailing_6M_Avg_Savings DOUBLE,
    Trailing_12M_Avg_Savings DOUBLE,
    Target_FI_Today DOUBLE,
    Coast_FI_Today DOUBLE,
    Lean_FI_Today DOUBLE,
    Target_FI_Total_Future_Nominal DOUBLE,
    FI_Gap DOUBLE,
    FI_Gap_Monthly_Trend DOUBLE,
    Terminal_Wealth_Nominal_P50 DOUBLE,
    -- Performance Returns
    Real_Return_Assumed_Pct DOUBLE,
    Wealth_Velocity DOUBLE,
    Wealth_Acceleration DOUBLE,
    Real_NW_CAGR_3Y DOUBLE,
    -- Risk & Weights
    Current_FI_Coverage_Pct DOUBLE,
    Estimated_Months_To_FI_Linear DOUBLE,
    Months_To_FI_Conservative_P90 DOUBLE,
    Months_To_FI_Base_P50 DOUBLE,
    Months_To_FI_Aggressive_P10 DOUBLE,
    Probability_Of_Success_Pct DOUBLE,
    Years_To_FI_P50 DOUBLE,
    Runway_Months_Linear DOUBLE,
    Runway_Months_Stressed_P10 DOUBLE,
    Runway_Months_Base_P50 DOUBLE,
    Withdrawal_Rate_If_Retired_Now DOUBLE,
    Savings_Rate_Required DOUBLE,
    Savings_Rate_Actual DOUBLE,
    FI_Velocity DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.forecast_budget_variance (
    -- Identifiers
    MONTH_START_DATE DATE,
    MONTH_END_DATE DATE,
    YEAR_MONTH TEXT,
    -- Descriptors/Classifications
    Is_Core_Overspent BOOLEAN,
    Is_NonCore_Overspent BOOLEAN,
    Is_Investment_Underfunded BOOLEAN,
    Is_Income_Volatile BOOLEAN,
    Is_Budget_Month_Healthy BOOLEAN,
    -- Position Values
    Total_Income DOUBLE,
    Actual_Income DOUBLE,
    Budget_Income DOUBLE,
    Budget_Core_Expense_Target DOUBLE,
    Budget_NonCore_Expense_Target DOUBLE,
    Budget_Investment_Target DOUBLE,
    Budget_Surplus_Buffer DOUBLE,
    Budget_Total_Expense_Target DOUBLE,
    Actual_Core_Expense DOUBLE,
    Actual_NonCore_Expense DOUBLE,
    Investment_Deployed DOUBLE,
    Investment_Redeemed DOUBLE,
    Actual_Investment DOUBLE,
    Actual_Savings DOUBLE,
    Emergency_Fund_Gap DOUBLE,
    -- Risk & Weights
    Rule_Core_Pct_Budget DOUBLE,
    Rule_NonCore_Pct_Budget DOUBLE,
    Rule_Investment_Pct_Budget DOUBLE,
    Zero_Income_Runway_Months DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_portfolio_summary (
    -- Identifiers
    MONTH_START_DATE DATE,
    Max_Closing_Date DATE,
    ISIN TEXT,
    CURRENCY_ID TEXT,
    -- Descriptors/Classifications
    INSTRUMENT_NAME TEXT,
    INSTRUMENT_CLASS TEXT,
    INSTRUMENT_TYPE TEXT,
    INSTRUMENT_SUBTYPE TEXT,
    SECTOR TEXT,
    Rebalance_Required BOOLEAN,
    -- Position Values
    ISIN_Market_Value DOUBLE,
    ISIN_Book_Value DOUBLE,
    -- Local/FX Values
    ISIN_Market_Value_Local DOUBLE,
    ISIN_Book_Value_Local DOUBLE,
    -- Absolute Returns
    ISIN_Unrealized_PnL DOUBLE,
    ISIN_Asset_PnL DOUBLE,
    ISIN_Forex_PnL DOUBLE,
    ISIN_Forex_Contribution_Pct DOUBLE,
    -- Performance Returns
    ISIN_XIRR DOUBLE,
    ISIN_XIRR_Local DOUBLE,
    ISIN_FX_XIRR_Impact DOUBLE,
    -- Benchmark Comparisons
    ISIN_BM_XIRR DOUBLE,
    ISIN_BM_XIRR_Local DOUBLE,
    ISIN_Active_Return DOUBLE,
    ISIN_Active_Return_Local DOUBLE,
    -- Risk & Weights
    ISIN_Weight DOUBLE,
    Class_Weight DOUBLE,
    Class_Target_Weight DOUBLE,
    Class_Drift DOUBLE,
    Sector_Weight DOUBLE,
    Monthly_Market_Value_Change_Pct DOUBLE,
    -- Tax & Harvesting
    ISIN_Harvestable_Loss DOUBLE,
    Tax_Harvesting_Priority_Score DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.cashflow_efficiency_analytics (
    -- Identifiers
    MONTH_START_DATE DATE,
    MONTH_END_DATE DATE,
    YEAR_MONTH TEXT,
    -- Descriptors/Classifications
    Is_Surplus_Month BOOLEAN,
    Is_Investment_Target_Met BOOLEAN,
    -- Position Values
    Total_Income DOUBLE,
    Total_Cash_Income DOUBLE,
    Total_Non_Cash_Income DOUBLE,
    Total_Expense DOUBLE,
    Active_Income DOUBLE,
    Passive_Income DOUBLE,
    Dividend_Income DOUBLE,
    Interest_Income DOUBLE,
    Core_Expense DOUBLE,
    NonCore_Expense DOUBLE,
    Total_Cash_Expense DOUBLE,
    Total_Non_Cash_Expense DOUBLE,
    Total_Investment_Deployed DOUBLE,
    Total_Investment_Redeemed DOUBLE,
    Redemption_Gain_Loss_Value DOUBLE,
    Net_Investment_Flow DOUBLE,
    Gross_Surplus DOUBLE,
    Net_Surplus_After_Invest DOUBLE,
    Income_MoM_Delta DOUBLE,
    Expense_MoM_Delta DOUBLE,
    Investment_MoM_Delta DOUBLE,
    Trailing_3M_Avg_Income DOUBLE,
    Trailing_3M_Avg_Expense DOUBLE,
    Trailing_3M_Avg_Investment DOUBLE,
    -- Risk & Weights
    Savings_Rate_Pct DOUBLE,
    Investment_Rate_Pct DOUBLE,
    Active_Income_Share_Pct DOUBLE,
    Passive_Income_Share_Pct DOUBLE,
    Core_Expense_Share_Pct DOUBLE,
    NonCore_Expense_Share_Pct DOUBLE,
    Income_MoM_Pct DOUBLE,
    Expense_MoM_Pct DOUBLE,
    Trailing_3M_Avg_Savings_Rate DOUBLE,
    Trailing_3M_Avg_Investment_Rate DOUBLE,
    Liquidity_Ratio_Months DOUBLE,
    Debt_to_Asset_Ratio_Pct DOUBLE,
    YoY_Net_Worth_Growth_Pct DOUBLE,
    YoY_Net_Worth_Growth_Pct_Real DOUBLE,
    Expense_to_NW_Ratio DOUBLE,
    Emergency_Fund_Coverage DOUBLE,
    -- Income Resilience
    Passive_Income_Core_Expense_Coverage_Ratio DOUBLE,
    Active_Income_Dependency_Pct DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_by_isin (
    -- Identifiers
    Closing_Date DATE NOT NULL,
    ISIN TEXT NOT NULL,
    CURRENCY_ID TEXT,
    -- Descriptors/Classifications
    INSTRUMENT_NAME TEXT,
    INSTRUMENT_CLASS TEXT,
    INSTRUMENT_TYPE TEXT,
    INSTRUMENT_SUBTYPE TEXT,
    SECTOR TEXT,
    COUNTRY TEXT,
    GEO TEXT,
    -- Position Values
    Total_Invested_Value DOUBLE,
    Total_Current_Value DOUBLE,
    Total_Quantity DOUBLE,
    Total_Stocks DOUBLE,
    -- Local/FX Values
    Total_Invested_Value_Local DOUBLE,
    Total_Current_Value_Local DOUBLE,
    Current_FX_Rate DOUBLE,
    Blended_FX_Buy_Rate DOUBLE,
    Currency_Appreciation_Pct DOUBLE,
    -- Absolute Returns
    Unrealized_PL DOUBLE,
    Asset_PnL DOUBLE,
    Forex_PnL DOUBLE,
    Forex_Contribution_Pct DOUBLE,
    Absolute_Return DOUBLE,
    -- Performance Returns
    CAGR DOUBLE,
    XIRR DOUBLE,
    XIRR_Local DOUBLE,
    FX_XIRR_Impact DOUBLE,
    After_Tax_XIRR DOUBLE,
    -- Benchmark Comparisons
    BM_CAGR DOUBLE,
    BM_XIRR DOUBLE,
    BM_XIRR_Local DOUBLE,
    Active_Return DOUBLE,
    Active_Return_Local DOUBLE,
    Is_Lagging_Benchmark BIGINT,
    Outperforming_Lot_Ratio DOUBLE,
    -- Risk & Weights
    Max_Drawdown DOUBLE,
    Weight DOUBLE,
    -- Tax & Harvesting
    Unrealized_LTCG DOUBLE,
    Unrealized_STCG DOUBLE,
    Unrealized_Gain DOUBLE,
    Unrealized_LTCL DOUBLE,
    Unrealized_STCL DOUBLE,
    Unrealized_Loss DOUBLE,
    LTCG_Tax_If_Sold DOUBLE,
    STCG_Tax_If_Sold DOUBLE,
    FY_Realized_LTCG DOUBLE,
    FY_Realized_STCG DOUBLE,
    FY_Realized_Gain DOUBLE,
    FY_Realized_LTCL DOUBLE,
    FY_Realized_STCL DOUBLE,
    FY_Realized_Loss DOUBLE,
    FY_Realized_Net_PnL DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_by_subtype (
    -- Identifiers
    Closing_Date DATE NOT NULL,
    INSTRUMENT_SUBTYPE TEXT NOT NULL,
    -- Descriptors/Classifications
    INSTRUMENT_CLASS TEXT NOT NULL,
    -- Position Values
    Total_Invested_Value DOUBLE,
    Total_Current_Value DOUBLE,
    Total_Quantity DOUBLE,
    Total_Stocks DOUBLE,
    -- Absolute Returns
    Unrealized_PL DOUBLE,
    Asset_PnL DOUBLE,
    Forex_PnL DOUBLE,
    Forex_Contribution_Pct DOUBLE,
    Absolute_Return DOUBLE,
    -- Performance Returns
    XIRR DOUBLE,
    After_Tax_XIRR DOUBLE,
    -- Benchmark Comparisons
    BM_XIRR DOUBLE,
    Active_Return DOUBLE,
    -- Risk & Weights
    Max_Drawdown DOUBLE,
    Weight DOUBLE,
    -- Tax & Harvesting
    Unrealized_Gain DOUBLE,
    Unrealized_Loss DOUBLE,
    FY_Realized_Gain DOUBLE,
    FY_Realized_Loss DOUBLE,
    FY_Realized_Net_PnL DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_by_class (
    -- Identifiers
    Closing_Date DATE NOT NULL,
    INSTRUMENT_CLASS TEXT NOT NULL,
    -- Position Values
    Total_Invested_Value DOUBLE,
    Total_Current_Value DOUBLE,
    Total_Quantity DOUBLE,
    Total_Stocks DOUBLE,
    -- Absolute Returns
    Unrealized_PL DOUBLE,
    Asset_PnL DOUBLE,
    Forex_PnL DOUBLE,
    Forex_Contribution_Pct DOUBLE,
    Absolute_Return DOUBLE,
    -- Performance Returns
    XIRR DOUBLE,
    After_Tax_XIRR DOUBLE,
    -- Benchmark Comparisons
    BM_XIRR DOUBLE,
    Active_Return DOUBLE,
    -- Risk & Weights
    Max_Drawdown DOUBLE,
    Weight DOUBLE,
    -- Tax & Harvesting
    Unrealized_Gain DOUBLE,
    Unrealized_Loss DOUBLE,
    FY_Realized_Gain DOUBLE,
    FY_Realized_Loss DOUBLE,
    FY_Realized_Net_PnL DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_by_instrument_type (
    -- Identifiers
    Closing_Date DATE NOT NULL,
    INSTRUMENT_TYPE TEXT NOT NULL,
    -- Position Values
    Total_Invested_Value DOUBLE,
    Total_Current_Value DOUBLE,
    Total_Quantity DOUBLE,
    Total_Stocks DOUBLE,
    -- Absolute Returns
    Unrealized_PL DOUBLE,
    Asset_PnL DOUBLE,
    Forex_PnL DOUBLE,
    Forex_Contribution_Pct DOUBLE,
    Absolute_Return DOUBLE,
    -- Performance Returns
    XIRR DOUBLE,
    After_Tax_XIRR DOUBLE,
    -- Benchmark Comparisons
    BM_XIRR DOUBLE,
    Active_Return DOUBLE,
    -- Risk & Weights
    Max_Drawdown DOUBLE,
    Weight DOUBLE,
    -- Tax & Harvesting
    Unrealized_Gain DOUBLE,
    Unrealized_Loss DOUBLE,
    FY_Realized_Gain DOUBLE,
    FY_Realized_Loss DOUBLE,
    FY_Realized_Net_PnL DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_by_sector (
    -- Identifiers
    Closing_Date DATE NOT NULL,
    SECTOR TEXT NOT NULL,
    -- Position Values
    Total_Invested_Value DOUBLE,
    Total_Current_Value DOUBLE,
    Total_Quantity DOUBLE,
    Total_Stocks DOUBLE,
    -- Absolute Returns
    Unrealized_PL DOUBLE,
    Asset_PnL DOUBLE,
    Forex_PnL DOUBLE,
    Forex_Contribution_Pct DOUBLE,
    Absolute_Return DOUBLE,
    -- Performance Returns
    XIRR DOUBLE,
    After_Tax_XIRR DOUBLE,
    -- Benchmark Comparisons
    BM_XIRR DOUBLE,
    Active_Return DOUBLE,
    -- Risk & Weights
    Max_Drawdown DOUBLE,
    Weight DOUBLE,
    -- Tax & Harvesting
    Unrealized_Gain DOUBLE,
    Unrealized_Loss DOUBLE,
    FY_Realized_Gain DOUBLE,
    FY_Realized_Loss DOUBLE,
    FY_Realized_Net_PnL DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_by_industry (
    -- Identifiers
    Closing_Date DATE NOT NULL,
    INDUSTRY TEXT NOT NULL,
    -- Position Values
    Total_Invested_Value DOUBLE,
    Total_Current_Value DOUBLE,
    Total_Quantity DOUBLE,
    Total_Stocks DOUBLE,
    -- Absolute Returns
    Unrealized_PL DOUBLE,
    Asset_PnL DOUBLE,
    Forex_PnL DOUBLE,
    Forex_Contribution_Pct DOUBLE,
    Absolute_Return DOUBLE,
    -- Performance Returns
    XIRR DOUBLE,
    After_Tax_XIRR DOUBLE,
    -- Benchmark Comparisons
    BM_XIRR DOUBLE,
    Active_Return DOUBLE,
    -- Risk & Weights
    Max_Drawdown DOUBLE,
    Weight DOUBLE,
    -- Tax & Harvesting
    Unrealized_Gain DOUBLE,
    Unrealized_Loss DOUBLE,
    FY_Realized_Gain DOUBLE,
    FY_Realized_Loss DOUBLE,
    FY_Realized_Net_PnL DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_by_portfolio (
    -- Identifiers
    Closing_Date DATE NOT NULL,
    -- Position Values
    Total_Invested_Value DOUBLE,
    Total_Current_Value DOUBLE,
    Total_Quantity DOUBLE,
    Total_Stocks DOUBLE,
    -- Absolute Returns
    Unrealized_PL DOUBLE,
    Asset_PnL DOUBLE,
    Forex_PnL DOUBLE,
    Forex_Contribution_Pct DOUBLE,
    Absolute_Return DOUBLE,
    -- Performance Returns
    XIRR DOUBLE,
    After_Tax_XIRR DOUBLE,
    -- Benchmark Comparisons
    BM_XIRR DOUBLE,
    Active_Return DOUBLE,
    -- Risk & Weights
    Max_Drawdown DOUBLE,
    Weight DOUBLE,
    -- Tax & Harvesting
    Unrealized_Gain DOUBLE,
    Unrealized_Loss DOUBLE,
    FY_Realized_Gain DOUBLE,
    FY_Realized_Loss DOUBLE,
    FY_Realized_Net_PnL DOUBLE,
    LTCG_Tax_If_Sold DOUBLE,
    STCG_Tax_If_Sold DOUBLE,
    Total_Tax_If_Sold DOUBLE,
    -- Portfolio Concentration
    Top1_Holding_Weight DOUBLE,
    Top5_Holdings_Weight DOUBLE,
    Top10_Holdings_Weight DOUBLE,
    HHI_Score DOUBLE,
    Effective_Holdings_Count DOUBLE,
    -- LTCG Maturity Ladder
    LTCG_Maturing_30D DOUBLE,
    LTCG_Maturing_90D DOUBLE,
    LTCG_Maturing_180D DOUBLE,
    LTCG_Maturing_365D DOUBLE,
    LTCG_Mature_Value DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_by_geo (
    -- Identifiers
    Closing_Date DATE NOT NULL,
    GEO TEXT NOT NULL,
    -- Position Values
    Total_Invested_Value DOUBLE,
    Total_Current_Value DOUBLE,
    Total_Quantity DOUBLE,
    Total_Stocks DOUBLE,
    -- Absolute Returns
    Unrealized_PL DOUBLE,
    Asset_PnL DOUBLE,
    Forex_PnL DOUBLE,
    Forex_Contribution_Pct DOUBLE,
    Absolute_Return DOUBLE,
    -- Performance Returns
    XIRR DOUBLE,
    After_Tax_XIRR DOUBLE,
    -- Benchmark Comparisons
    BM_XIRR DOUBLE,
    Active_Return DOUBLE,
    -- Risk & Weights
    Max_Drawdown DOUBLE,
    Weight DOUBLE,
    -- Tax & Harvesting
    Unrealized_Gain DOUBLE,
    Unrealized_Loss DOUBLE,
    FY_Realized_Gain DOUBLE,
    FY_Realized_Loss DOUBLE,
    FY_Realized_Net_PnL DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_by_country (
    -- Identifiers
    Closing_Date DATE NOT NULL,
    COUNTRY TEXT NOT NULL,
    -- Position Values
    Total_Invested_Value DOUBLE,
    Total_Current_Value DOUBLE,
    Total_Quantity DOUBLE,
    Total_Stocks DOUBLE,
    -- Local/FX Values
    Total_Invested_Value_Local DOUBLE,
    Total_Current_Value_Local DOUBLE,
    Current_FX_Rate DOUBLE,
    Blended_FX_Buy_Rate DOUBLE,
    Currency_Appreciation_Pct DOUBLE,
    -- Absolute Returns
    Unrealized_PL DOUBLE,
    Asset_PnL DOUBLE,
    Forex_PnL DOUBLE,
    Forex_Contribution_Pct DOUBLE,
    Absolute_Return DOUBLE,
    -- Performance Returns
    XIRR DOUBLE,
    After_Tax_XIRR DOUBLE,
    -- Benchmark Comparisons
    BM_XIRR DOUBLE,
    Active_Return DOUBLE,
    XIRR_Local DOUBLE,
    BM_XIRR_Local DOUBLE,
    Active_Return_Local DOUBLE,
    FX_XIRR_Impact DOUBLE,
    -- Risk & Weights
    Max_Drawdown DOUBLE,
    Weight DOUBLE,
    -- Tax & Harvesting
    Unrealized_Gain DOUBLE,
    Unrealized_Loss DOUBLE,
    FY_Realized_Gain DOUBLE,
    FY_Realized_Loss DOUBLE,
    FY_Realized_Net_PnL DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.investment_by_currency (
    -- Identifiers
    Closing_Date DATE NOT NULL,
    CURRENCY_ID TEXT NOT NULL,
    -- Position Values
    Total_Invested_Value DOUBLE,
    Total_Current_Value DOUBLE,
    Total_Quantity DOUBLE,
    Total_Stocks DOUBLE,
    -- Local/FX Values
    Total_Invested_Value_Local DOUBLE,
    Total_Current_Value_Local DOUBLE,
    Current_FX_Rate DOUBLE,
    Blended_FX_Buy_Rate DOUBLE,
    Currency_Appreciation_Pct DOUBLE,
    -- Absolute Returns
    Unrealized_PL DOUBLE,
    Asset_PnL DOUBLE,
    Forex_PnL DOUBLE,
    Forex_Contribution_Pct DOUBLE,
    Absolute_Return DOUBLE,
    -- Performance Returns
    XIRR DOUBLE,
    XIRR_Local DOUBLE,
    FX_XIRR_Impact DOUBLE,
    After_Tax_XIRR DOUBLE,
    -- Benchmark Comparisons
    BM_XIRR DOUBLE,
    BM_XIRR_Local DOUBLE,
    Active_Return DOUBLE,
    Active_Return_Local DOUBLE,
    -- Risk & Weights
    Max_Drawdown DOUBLE,
    Weight DOUBLE,
    -- Tax & Harvesting
    Unrealized_Gain DOUBLE,
    Unrealized_Loss DOUBLE,
    FY_Realized_Gain DOUBLE,
    FY_Realized_Loss DOUBLE,
    FY_Realized_Net_PnL DOUBLE
);

CREATE TABLE IF NOT EXISTS gold.cashflow_activity_summary (
    -- Identifiers
    MONTH_START_DATE DATE,
    MONTH_END_DATE DATE,
    YEAR_MONTH TEXT,
    -- Position Values
    Opening_Cash_Balance DOUBLE,
    Closing_Cash_Balance DOUBLE,
    Net_Cash_Movement DOUBLE,
    Cash_Inflow_Operating DOUBLE,
    Cash_Outflow_Operating DOUBLE,
    Net_Cashflow_Operating DOUBLE,
    Cash_Inflow_Investing DOUBLE,
    Cash_Outflow_Investing DOUBLE,
    Net_Cashflow_Investing DOUBLE,
    Cash_Inflow_Financing DOUBLE,
    Cash_Outflow_Financing DOUBLE,
    Net_Cashflow_Financing DOUBLE,
    Internal_Transfer_Inflow DOUBLE,
    Internal_Transfer_Outflow DOUBLE,
    Net_Internal_Transfers DOUBLE,
    Total_Cash_Expenses DOUBLE,
    Total_Non_Cash_Expenses DOUBLE,
    Total_Cash_Inflow DOUBLE,
    Total_Cash_Outflow DOUBLE,
    Calculated_Net_Cashflow DOUBLE,
    Unreconciled_Difference DOUBLE
);

-- Additive migrations for tax estimate coverage fields.
ALTER TABLE gold.tax_financial_year_summary ADD COLUMN IF NOT EXISTS Total_Estimated_Ledger_Tax DOUBLE;
ALTER TABLE gold.tax_financial_year_summary ADD COLUMN IF NOT EXISTS Ledger_Tax_Estimate_Count BIGINT;
ALTER TABLE gold.tax_financial_year_summary ADD COLUMN IF NOT EXISTS Ledger_Tax_Estimate_Missing_Count BIGINT;
ALTER TABLE gold.tax_financial_year_summary ADD COLUMN IF NOT EXISTS Investment_Tax_Estimate_Complete BOOLEAN;
ALTER TABLE gold.tax_financial_year_summary ADD COLUMN IF NOT EXISTS Ledger_Tax_Estimate_Complete BOOLEAN;
ALTER TABLE gold.tax_income_breakdown ADD COLUMN IF NOT EXISTS Estimated_Tax_Complete BOOLEAN;
ALTER TABLE gold.tax_reconciliation ADD COLUMN IF NOT EXISTS Estimated_Investment_Tax_Complete BOOLEAN;
ALTER TABLE gold.tax_reconciliation ADD COLUMN IF NOT EXISTS Estimated_Ledger_Tax DOUBLE;
ALTER TABLE gold.tax_reconciliation ADD COLUMN IF NOT EXISTS Ledger_Tax_Estimate_Count BIGINT;
ALTER TABLE gold.tax_reconciliation ADD COLUMN IF NOT EXISTS Ledger_Tax_Estimate_Missing_Count BIGINT;
ALTER TABLE gold.tax_reconciliation ADD COLUMN IF NOT EXISTS Estimated_Ledger_Tax_Complete BOOLEAN;
ALTER TABLE gold.tax_financial_year_summary ADD COLUMN IF NOT EXISTS Total_Indicative_Tax_Liability DOUBLE;
ALTER TABLE gold.tax_financial_year_summary ADD COLUMN IF NOT EXISTS Indicative_Net_Tax_Payable DOUBLE;
ALTER TABLE gold.tax_financial_year_summary ADD COLUMN IF NOT EXISTS Total_Tax_Estimate_Complete BOOLEAN;
ALTER TABLE gold.tax_reconciliation ADD COLUMN IF NOT EXISTS Total_Indicative_Tax_Liability DOUBLE;
ALTER TABLE gold.tax_reconciliation ADD COLUMN IF NOT EXISTS Indicative_Net_Tax_Payable DOUBLE;
ALTER TABLE gold.tax_reconciliation ADD COLUMN IF NOT EXISTS Total_Tax_Estimate_Complete BOOLEAN;
"""
