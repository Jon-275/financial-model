-- Fixed operations on the one disposable fixture workbook, for tests/engine_state_mac.py.
-- open, close and save follow tests/shared_state_mac.applescript. run and call start the
-- engine's macros, edit types a number into an input cell, text types the one text a case
-- uses into an input cell, formula types the one volatile formula a case uses into an input
-- cell, settings reads what a run must give back: Excel's settings and each sheet's
-- protection, and facts runs the facts mode of the parity harness on a fixture folder.
on run argv
    set actionName to item 1 of argv
    set expectedName to item 2 of argv
    set expectedPath to item 3 of argv
    set expectedHfs to (POSIX file expectedPath) as text
    if actionName is "open" then
        set hashLine to do shell script "/usr/bin/shasum -a 256 " & quoted form of expectedPath
        if hashLine does not start with ((item 4 of argv) & "  ") then error "The session workbook fingerprint differs."
        set excelBundle to POSIX path of (path to application "Microsoft Excel")
    end if
    with timeout of 600 seconds
        tell application "Microsoft Excel"
            if actionName is "open" then
                if (count workbooks) is not 0 then error "Use an empty Excel session. The open workbooks were left in place."
                set priorSecurity to automation security
                try
                    open workbook workbook file name expectedPath update links do not update links read only false ignore read only recommended true add to mru false
                    if (count workbooks) is not 1 then error "Expected exactly one disposable test workbook."
                    set book to active workbook
                    set actualPath to full name of book
                    if (name of book) is not expectedName or (actualPath is not expectedPath and actualPath is not expectedHfs) then error "Excel opened a different workbook."
                    if automation security is not priorSecurity then error "Excel's automation security setting changed."
                    if calculation is not calculation automatic then error "Use the existing Automatic calculation setting for the test."
                    return "policy-unchanged|" & excelBundle
                on error originalMessage number originalNumber
                    try
                        if (count workbooks) is 1 then
                            set book to active workbook
                            set actualPath to full name of book
                            if (name of book) is expectedName and (actualPath is expectedPath or actualPath is expectedHfs) then close book saving no
                        end if
                    on error cleanupMessage
                        error (originalMessage & " Excel could not close the disposable workbook. " & cleanupMessage) number originalNumber
                    end try
                    error originalMessage number originalNumber
                end try
            end if
            if (count workbooks) is not 1 then error "Expected exactly one disposable test workbook."
            set book to active workbook
            set actualPath to full name of book
            if (name of book) is not expectedName or (actualPath is not expectedPath and actualPath is not expectedHfs) then error "Excel has a different workbook open."
            if actionName is "close" then
                close book saving no
                if (count workbooks) is not 0 then error "Excel did not close the exact workbook."
                return "closed"
            end if
            if actionName is "save" then
                save book
                return "saved"
            end if
            if actionName is "run" then
                run VB macro ("'" & expectedName & "'!EngineTest_Run") arg1 ((item 4 of argv) as integer) arg2 ((item 5 of argv) as integer)
                return (run VB macro ("'" & expectedName & "'!EngineRunner_LastOutcome")) as text
            end if
            if actionName is "facts" then
                -- The facts mode of the parity harness (tests/engine_facts_mac.py): the macro reads
                -- the fixture folder inside Excel's container and always leaves done.txt there.
                with timeout of 1800 seconds
                    run VB macro ("'" & expectedName & "'!ParityFacts_RunIn") arg1 (item 4 of argv)
                end timeout
                return "ran"
            end if
            if actionName is "call" then
                set macroName to item 4 of argv
                if macroName is not in {"CalculatePlan", "CalculateMarket", "CancelCalculate", "ViewPath"} then error "Unknown engine macro."
                run VB macro ("'" & expectedName & "'!" & macroName)
                return (run VB macro ("'" & expectedName & "'!EngineRunner_LastOutcome")) as text
            end if
            if actionName is "edit" then
                set value of range (item 5 of argv) of worksheet (item 4 of argv) of book to ((item 6 of argv) as real)
                calculate
                return "edited"
            end if
            if actionName is "text" then
                -- As a user types 'TRUE. Without the apostrophe Excel reads the entry TRUE as the
                -- logical value; with it the cell holds the text, and the apostrophe is not part of
                -- it. The case reads the saved cell back and fails unless it holds the text TRUE.
                if (item 6 of argv) is not "TRUE" then error "Unknown engine state text."
                set value of range (item 5 of argv) of worksheet (item 4 of argv) of book to ("'" & (item 6 of argv))
                calculate
                return "edited"
            end if
            if actionName is "formula" then
                if (item 6 of argv) is not "=RAND()" then error "Unknown engine state formula."
                set formula of range (item 5 of argv) of worksheet (item 4 of argv) of book to (item 6 of argv)
                calculate
                return "edited"
            end if
            if actionName is "settings" then
                -- One labelled line per setting, so a difference names its setting. The mouse pointer
                -- is not read: "cursor as text" is not a property of Excel's dictionary.
                -- Excel for Mac reports its own status bar as the text "false" before any macro has
                -- set the bar and as "FALSE" after VBA hands it back with StatusBar = False. In both
                -- states the bar shows Excel's own text (seen as "Ready" in Excel 16.115), so the two
                -- spellings are one state; any other text is compared exactly.
                set statusText to (status bar as text)
                ignoring case
                    if statusText is "false" then set statusText to "Excel's own"
                end ignoring
                set observed to {"calculation=" & (calculation as text), "enable events=" & (enable events as text), "screen updating=" & (screen updating as text), "display status bar=" & (display status bar as text), "status bar=" & statusText, "enable cancel key=" & (enable cancel key as text)}
                repeat with sheetIndex from 1 to (count worksheets of book)
                    set target to worksheet sheetIndex of book
                    set end of observed to "sheet " & (name of target) & "=" & (protect contents of target as text) & "/" & (protect drawing objects of target as text) & "/" & (protect scenarios of target as text) & "/" & (protection mode of target as text)
                end repeat
                set AppleScript's text item delimiters to linefeed
                return observed as text
            end if
            error "Unknown engine state action."
        end tell
    end timeout
end run
