Attribute VB_Name = "EngineTypes"
Option Explicit

' Constants every engine module shares. This module holds no code and no law data.
'
' ENGINE_VERSION is part of every stored context: a workbook whose results were written
' by another engine version shows them as out of date. The workbook's version cell must
' equal it, or no run starts.

Public Const ENGINE_VERSION As String = "1.8.0-skeleton"
Public Const ENGINE_ERROR As Long = 20810
Public Const ENGINE_CANCELLED As Long = 18

' What one run calculates.
Public Const ENGINE_RUN_BASE As Long = 1
Public Const ENGINE_RUN_MARKET As Long = 2
Public Const ENGINE_RUN_VIEW As Long = 3

' How a run ended.
Public Const ENGINE_OUTCOME_DONE As String = "done"
Public Const ENGINE_OUTCOME_FAILED As String = "failed"
Public Const ENGINE_OUTCOME_CANCELLED As String = "cancelled"
Public Const ENGINE_OUTCOME_INCOMPLETE As String = "incomplete"
Public Const ENGINE_OUTCOME_BUSY As String = "busy"

' Fault stages of the test seam. Zero is a normal run. The count says where:
'   READ     the run stops after the inputs were read;
'   COMPUTE  path <count> stops with an error (the base plan is path 0);
'   CANCEL   Cancel is requested before path <count>;
'   REVIEW   path <count> returns Needs review;
'   WRITE    the write stops after <count> sheets, and the prior results are restored;
'   RESTORE  the write stops after <count> sheets, and the restore fails too;
'   BUSY     a second request arrives before path <count>, and the run goes on;
'   ABANDON  the write stops after <count> sheets and nothing is put back, as when
'            Excel itself stops part way through a write.
' The test entry point adds ENGINE_FAULT_RUN_STEP for a market run and twice that for a
' path view.
Public Const ENGINE_FAULT_NONE As Long = 0
Public Const ENGINE_FAULT_READ As Long = 1
Public Const ENGINE_FAULT_COMPUTE As Long = 2
Public Const ENGINE_FAULT_CANCEL As Long = 3
Public Const ENGINE_FAULT_REVIEW As Long = 4
Public Const ENGINE_FAULT_WRITE As Long = 5
Public Const ENGINE_FAULT_RESTORE As Long = 6
Public Const ENGINE_FAULT_BUSY As Long = 7
Public Const ENGINE_FAULT_ABANDON As Long = 8
Public Const ENGINE_FAULT_RUN_STEP As Long = 100

' The ledger sheets in write order. The base plan writes the first eight, a market batch
' the next two, and a path view the last one alone.
Public Const ENGINE_LEDGER_TOTAL As Long = 11
Public Const ENGINE_BASE_FIRST As Long = 1
Public Const ENGINE_BASE_LAST As Long = 8
Public Const ENGINE_MARKET_RESULTS As Long = 9
Public Const ENGINE_MARKET_PATHS As Long = 10
Public Const ENGINE_VIEW_LEDGER As Long = 11
Public Const ENGINE_PATH_FIELDS As Long = 4
Public Const ENGINE_SHOWN_PATHS As Long = 3
Public Const ENGINE_PATH_LIMIT As Long = 1000

' The raw input blocks in load order, and what one input cell can hold. The workbook's
' context formula gives each kind of cell a marker of its own, so a cell that changes its
' kind changes the live context.
Public Const ENGINE_BLOCK_PLAN As Long = 1
Public Const ENGINE_BLOCK_MARKET As Long = 2
Public Const ENGINE_BLOCK_VIEW As Long = 3
Public Const ENGINE_BLOCK_SAMPLES As Long = 4
Public Const ENGINE_BLOCK_TOTAL As Long = 4
Public Const ENGINE_CELL_BLANK As Long = 0
Public Const ENGINE_CELL_NUMBER As Long = 1
Public Const ENGINE_CELL_TEXT As Long = 2
Public Const ENGINE_CELL_FLAG As Long = 3

' How one path ended.
Public Const ENGINE_PATH_POSTED As Long = 0
Public Const ENGINE_PATH_REVIEW As Long = 1
