-- Fixed operations on the one throwaway workbook of tests/excel_digits_mac.py. ready, open,
-- close and save follow tests/engine_state_mac.applescript; measure and readback start the
-- two macros of tests/ExcelDigits.bas on the session folder. Every Apple event runs under
-- the timeout the driver passes. A refusal of this script starts with "refused:", so the
-- driver can tell it from an error Excel itself gives for the file. Excel is never quit
-- and no workbook but the named one is closed.
on run argv
    set actionName to item 1 of argv
    set expectedName to item 2 of argv
    set expectedPath to item 3 of argv
    set limitSeconds to (item 4 of argv) as integer
    set expectedHfs to (POSIX file expectedPath) as text
    if actionName is "open" then
        set hashLine to do shell script "/usr/bin/shasum -a 256 " & quoted form of expectedPath
        if hashLine does not start with ((item 5 of argv) & "  ") then error "refused: The session workbook fingerprint differs."
        set excelBundle to POSIX path of (path to application "Microsoft Excel")
    end if
    with timeout of limitSeconds seconds
        tell application "Microsoft Excel"
            if actionName is "ready" then
                if (count workbooks) is not 0 then error "refused: Use an empty Excel session. The open workbooks were left in place."
                return "ready"
            end if
            if actionName is "open" then
                if (count workbooks) is not 0 then error "refused: Use an empty Excel session. The open workbooks were left in place."
                set priorSecurity to automation security
                try
                    open workbook workbook file name expectedPath update links do not update links read only false ignore read only recommended true add to mru false
                    if (count workbooks) is not 1 then error "refused: Expected exactly one throwaway test workbook."
                    set book to active workbook
                    set actualPath to full name of book
                    if (name of book) is not expectedName or (actualPath is not expectedPath and actualPath is not expectedHfs) then error "refused: Excel opened a different workbook."
                    if automation security is not priorSecurity then error "refused: Excel's automation security setting changed."
                    if calculation is not calculation automatic then error "refused: Use the existing Automatic calculation setting for the test."
                    return "policy-unchanged|" & excelBundle
                on error originalMessage number originalNumber
                    try
                        if (count workbooks) is 1 then
                            set book to active workbook
                            set actualPath to full name of book
                            if (name of book) is expectedName and (actualPath is expectedPath or actualPath is expectedHfs) then close book saving no
                        end if
                    on error cleanupMessage
                        error (originalMessage & " Excel could not close the throwaway workbook. " & cleanupMessage) number originalNumber
                    end try
                    error originalMessage number originalNumber
                end try
            end if
            if (count workbooks) is not 1 then error "refused: Expected exactly one throwaway test workbook."
            set book to active workbook
            set actualPath to full name of book
            if (name of book) is not expectedName or (actualPath is not expectedPath and actualPath is not expectedHfs) then error "refused: Excel has a different workbook open."
            if actionName is "close" then
                close book saving no
                if (count workbooks) is not 0 then error "refused: Excel did not close the exact workbook."
                return "closed"
            end if
            if actionName is "save" then
                save book
                return "saved"
            end if
            if actionName is "measure" then
                run VB macro ("'" & expectedName & "'!ExcelDigits_Measure") arg1 (item 5 of argv)
                return "ran"
            end if
            if actionName is "readback" then
                run VB macro ("'" & expectedName & "'!ExcelDigits_ReadBack") arg1 (item 5 of argv)
                return "ran"
            end if
            error "refused: Unknown action."
        end tell
    end timeout
end run
