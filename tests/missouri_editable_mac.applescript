on run argv
    set actionName to item 1 of argv
    set expectedName to item 2 of argv
    set expectedPath to item 3 of argv
    set expectedHfs to (POSIX file expectedPath) as text
    set timeoutSeconds to 240
    if actionName is "run" then set timeoutSeconds to 7200
    if actionName is "open" then
        set hashLine to do shell script "/usr/bin/shasum -a 256 " & quoted form of expectedPath
        if hashLine does not start with ((item 4 of argv) & "  ") then error "The session workbook fingerprint differs."
        set excelBundle to POSIX path of (path to application "Microsoft Excel")
    end if
    with timeout of timeoutSeconds seconds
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
            if calculation is not calculation automatic then error "Use the existing Automatic calculation setting for the test."

            set planEditor to worksheet "Plan Inputs" of book
            set riskData to worksheet "Risk_Data" of book
            set reportSheet to worksheet "Summary" of book
            if actionName is "select" then
                set filingProfile to item 4 of argv
                if filingProfile is not "Single" and filingProfile is not "Joint" then error "Use a supported Missouri profile."
                set value of range "B4" of planEditor to 3
                set value of range "F9" of planEditor to "MO"
                set value of range "F10" of planEditor to filingProfile
                calculate full
                set routeSheet to worksheet "Market_Paths" of book
                set routeStatus to value of range "AL3" of routeSheet as text
                if routeStatus is not "OK" then error "Missouri inputs are not ready. " & routeStatus
                set planStatus to value of range "B8" of reportSheet as text
                if planStatus does not start with "Base plan covers spending and taxes" and planStatus does not start with "First shortfall at age " then error "No Missouri base result. " & planStatus
                return "selected"
            end if
            if actionName is "edit" then
                set editCell to item 4 of argv
                if editCell is not "F32" then error "Edit only the scenario 3 retirement budget."
                set editValue to item 5 of argv as real
                set value of range editCell of planEditor to editValue
                calculate full
                if value of range "Z1" of riskData is not "stale" then error "The budget edit did not make the prior risk results stale."
                return "edited"
            end if
            if actionName is "save" then
                save book
                return "saved"
            end if
            if actionName is "run" then
                run VB Macro ("'" & expectedName & "'!RunMarketRisk")
                if calculation is not calculation automatic then error "The market runner did not restore Automatic calculation."
                if value of range "Z1" of riskData is not "current" or value of range "Z6" of riskData is not "complete" then error "The native market batch did not complete."
                return "returned"
            end if
            if actionName is "inspect" then
                set ranks to worksheet "Funding_Path_Data" of book
                set activeInputs to worksheet "Inputs" of book
                set riskSettings to worksheet "Risk_Settings" of book
                set selectedPlan to {value of range "B4" of planEditor, value of range "B136" of activeInputs, value of range "B137" of activeInputs}
                set marketRun to {value of range "B29" of riskSettings, value of range "B30" of riskSettings, value of range "Z1" of riskData, value of range "Z6" of riskData, value of range "AB3" of riskData}
                set positions to {value of range "A8" of ranks, value of range "A9" of ranks, value of range "A10" of ranks}
                set captions to {value of range "B8" of reportSheet, value of range "K22" of reportSheet}
                set observed to selectedPlan & marketRun & positions & captions
                set AppleScript's text item delimiters to linefeed
                return observed as text
            end if
            error "Unknown Missouri desktop action."
        end tell
    end timeout
end run
