Option Explicit

' Exact number transport for the parity harness. Never packaged into the product workbook.
'
' A number travels as four integers: sign, high, low, exponent. The value is
' (-1)^sign * (high * 2^26 + low) * 2^exponent (parity rule 6). There is one text for
' each double, the same one tests/engine_fixture.py writes:
'   zero is "0 0 0 0" and negative zero is "1 0 0 0";
'   a normal number has 2^52 <= high * 2^26 + low < 2^53;
'   a subnormal number has exponent -1074 and a smaller mantissa.
' Infinity and NaN have no text and are refused. They are told by their exponent bits,
' not by a comparison, so the refusal does not rest on how the host compares a NaN. Any
' text that is not the one text of a double is refused as well.
'
' No decimal text of a fractional number is printed or parsed here: only whole numbers
' pass through CStr and CLng. Every constant is a whole number that a Long holds, or is
' built from such numbers.

Private Const PARITY_REFUSED As Long = 20701
Private Const MIN_EXPONENT As Long = -1074
Private Const MAX_EXPONENT As Long = 971
Private Const HIGH_LIMIT As Long = 134217728
Private Const LOW_LIMIT As Long = 67108864
Private Const EXPONENT_BITS As Long = 2146435072
Private Const HEX_DIGITS As String = "0123456789ABCDEF"
Private Const PLAIN_CHARACTERS As String = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-~"

Private mReady As Boolean
Private mPow2(-1074 To 971) As Double
Private mTwo26 As Double
Private mTwo52 As Double
Private mTwo53 As Double
Private mTwo79 As Double
Private mScratch As Integer
Private mScratchPath As String

' Build the powers of two and the limits once. Every step is exact.
Private Sub Prepare()
    Dim k As Long
    Dim p As Double
    If mReady Then Exit Sub
    mTwo26 = LOW_LIMIT
    mTwo52 = mTwo26 * mTwo26
    mTwo53 = mTwo52 * 2
    mTwo79 = mTwo53 * mTwo26
    p = 1
    For k = 0 To MAX_EXPONENT
        mPow2(k) = p
        p = p * 2
    Next k
    p = 1
    For k = -1 To MIN_EXPONENT Step -1
        p = p / 2
        mPow2(k) = p
    Next k
    mReady = True
End Sub

' Stop with the harness's own error number and a plain reason.
Private Sub Refuse(ByVal reason As String)
    Err.Raise PARITY_REFUSED, "ParityCodec", reason
End Sub

' Open the scratch file that shows the bits of a number. Call once before encoding.
Public Sub ParityCodec_Begin(ByVal folderName As String)
    Prepare
    If mScratch <> 0 Then Refuse "ParityCodec_Begin was called twice."
    mScratchPath = folderName & "/parity-scratch.bin"
    mScratch = FreeFile
    Open mScratchPath For Binary As #mScratch
End Sub

' Close and delete the scratch file. Safe to call when it is not open.
Public Sub ParityCodec_End()
    If mScratch = 0 Then Exit Sub
    Close #mScratch
    mScratch = 0
    Kill mScratchPath
End Sub

' The top 32 bits of a double: its sign, its exponent and the top of its mantissa. The
' eight bytes are written to the scratch file and the top four read back as a Long. A
' negative result is a set sign bit, which is how zero is told from negative zero:
' arithmetic cannot tell them apart without producing infinity. All eleven exponent
' bits set is infinity or NaN.
Private Function TopBits(ByVal x As Double) As Long
    Dim topHalf As Long
    If mScratch = 0 Then Refuse "ParityCodec_Begin was not called before a number was encoded."
    Put #mScratch, 1, x
    Get #mScratch, 5, topHalf
    TopBits = topHalf
End Function

' The double for four integers. Refuses anything but the one text of a double.
Public Function ParityCodec_Decode(ByVal signBit As Long, ByVal high As Long, ByVal low As Long, _
                                   ByVal binaryExponent As Long) As Double
    Dim mantissa As Double
    Dim x As Double
    Dim allowed As Boolean
    Prepare
    If signBit < 0 Or signBit > 1 Or high < 0 Or high >= HIGH_LIMIT Or low < 0 Or low >= LOW_LIMIT Then
        Refuse "A transport integer is out of range."
    End If
    mantissa = CDbl(high) * mTwo26 + CDbl(low)
    If mantissa = 0 Then
        allowed = (binaryExponent = 0)
    ElseIf mantissa < mTwo52 Then
        allowed = (binaryExponent = MIN_EXPONENT)
    Else
        allowed = (binaryExponent >= MIN_EXPONENT And binaryExponent <= MAX_EXPONENT)
    End If
    If Not allowed Then Refuse "Four integers that are not the one text of a double."
    x = mantissa * mPow2(binaryExponent)
    If signBit = 1 Then x = -x
    ParityCodec_Decode = x
End Function

' The one text of a finite double. Refuses infinity and NaN.
Public Function ParityCodec_Encode(ByVal x As Double) As String
    Dim signBit As Long
    Dim e As Long
    Dim a As Double
    Dim high As Double
    Dim low As Double
    Dim topHalf As Long
    Prepare
    topHalf = TopBits(x)
    If (topHalf And EXPONENT_BITS) = EXPONENT_BITS Then Refuse "The exact transport does not carry infinity or NaN."
    If x = 0 Then
        If topHalf < 0 Then
            ParityCodec_Encode = "1 0 0 0"
        Else
            ParityCodec_Encode = "0 0 0 0"
        End If
        Exit Function
    End If
    a = Abs(x)
    If x < 0 Then signBit = 1
    Do While a >= mTwo79
        a = a / mTwo26
        e = e + 26
    Loop
    Do While a >= mTwo53
        a = a / 2
        e = e + 1
    Loop
    Do While a < mTwo26 And e - 26 >= MIN_EXPONENT
        a = a * mTwo26
        e = e - 26
    Loop
    Do While a < mTwo52 And e > MIN_EXPONENT
        a = a * 2
        e = e - 1
    Loop
    high = Int(a / mTwo26)
    low = a - high * mTwo26
    ParityCodec_Encode = CStr(signBit) & " " & CStr(CLng(high)) & " " & CStr(CLng(low)) & " " & CStr(e)
End Function

' A plain whole number from its text. Refuses any text CStr would not print for it.
Public Function ParityCodec_Whole(ByVal token As String) As Long
    Dim n As Long
    n = CLng(token)
    If CStr(n) <> token Then Refuse "Not a plain whole number: " & token
    ParityCodec_Whole = n
End Function

' The double held in tokens(first) to tokens(first + 3).
Public Function ParityCodec_FromTokens(ByRef tokens() As String, ByVal first As Long) As Double
    If UBound(tokens) < first + 3 Then Refuse "A number is four integers."
    ParityCodec_FromTokens = ParityCodec_Decode(ParityCodec_Whole(tokens(first)), _
        ParityCodec_Whole(tokens(first + 1)), ParityCodec_Whole(tokens(first + 2)), _
        ParityCodec_Whole(tokens(first + 3)))
End Function

' Every line of a text file whose lines end with LF or CRLF. In Excel for Mac 16.118
' Line Input ends a piece at LF and keeps a CR before it, and a CR alone ends no piece
' (docs/development/excel-digits.md, "Line ends"); LibreOffice ends a piece at LF too.
' Each piece is split again at LF by ParityCodec_PieceLines, which drops a CR before it,
' so LF and CRLF files read alike on both hosts. A line ended by CR alone is not split:
' a named limit, since no writer of the files the harness reads ends a line that way.
' Fills lines(1 To n) and returns n. The lines gather in a local array whose size is held in
' its own variable: in LibreOffice, a ReDim Preserve sized from the array's own UBound lost
' every line written to it.
Public Function ParityCodec_ReadLines(ByVal path As String, ByRef lines() As String) As Long
    Dim f As Integer
    Dim piece As String
    Dim parts() As String
    Dim held() As String
    Dim total As Long
    Dim room As Long
    Dim n As Long
    Dim k As Long
    n = 0
    room = 16
    ReDim held(1 To room)
    f = FreeFile
    Open path For Input As #f
    Do While Not EOF(f)
        Line Input #f, piece
        total = ParityCodec_PieceLines(piece, parts)
        For k = 1 To total
            n = n + 1
            If n > room Then
                room = 2 * room
                ReDim Preserve held(1 To room)
            End If
            held(n) = parts(k)
        Next k
    Loop
    Close #f
    If n > 0 Then
        ReDim lines(1 To n)
        For k = 1 To n
            lines(k) = held(k)
        Next k
    End If
    ParityCodec_ReadLines = n
End Function

' The lines of one piece that Line Input returned, as found(1 To n); returns n. The piece
' is split at each LF, an LF at its end adds no line, and a CR at the end of a line is dropped.
Public Function ParityCodec_PieceLines(ByVal piece As String, ByRef found() As String) As Long
    Dim pieces() As String
    Dim total As Long
    Dim k As Long
    If Len(piece) = 0 Then
        ReDim found(1 To 1)
        found(1) = ""
        ParityCodec_PieceLines = 1
        Exit Function
    End If
    pieces = Split(piece, Chr(10))
    total = UBound(pieces) - LBound(pieces) + 1
    If total > 1 And Right$(piece, 1) = Chr(10) Then total = total - 1
    ReDim found(1 To total)
    For k = 1 To total
        found(k) = pieces(LBound(pieces) + k - 1)
        If Right$(found(k), 1) = Chr(13) Then found(k) = Left$(found(k), Len(found(k)) - 1)
    Next k
    ParityCodec_PieceLines = total
End Function

' Read a values file: a "count n" line, then one number per line. Fills v(1 To n).
Public Function ParityCodec_ReadValues(ByVal path As String, ByRef v() As Double) As Long
    Dim lines() As String
    Dim total As Long
    Dim tokens() As String
    Dim n As Long
    Dim k As Long
    total = ParityCodec_ReadLines(path, lines)
    If total < 1 Then Refuse "The values file does not start with a count."
    tokens = Split(lines(1), " ")
    If UBound(tokens) <> 1 Then Refuse "The values file does not start with a count."
    If tokens(0) <> "count" Then Refuse "The values file does not start with a count."
    n = ParityCodec_Whole(tokens(1))
    If n < 0 Then Refuse "The values file has a negative count."
    If total - 1 < n Then Refuse "The values file holds fewer numbers than its count."
    If n > 0 Then ReDim v(1 To n)
    For k = 1 To n
        tokens = Split(lines(k + 1), " ")
        If UBound(tokens) <> 3 Then Refuse "A values line is four integers."
        v(k) = ParityCodec_FromTokens(tokens, 0)
    Next k
    If total - 1 > n Then Refuse "The values file holds more numbers than its count."
    ParityCodec_ReadValues = n
End Function

' Text as the ASCII token Python's quote(text, safe="") writes: letters, digits and
' _ . - ~ stay, and every other character becomes % and two capital hex digits.
Public Function ParityCodec_Quote(ByVal plain As String) As String
    Dim k As Long
    Dim code As Long
    Dim one As String
    Dim quoted As String
    For k = 1 To Len(plain)
        one = Mid(plain, k, 1)
        If InStr(PLAIN_CHARACTERS, one) > 0 Then
            quoted = quoted & one
        Else
            code = Asc(one)
            If code > 127 Then Refuse "The transport carries ASCII text only."
            quoted = quoted & "%" & Mid(HEX_DIGITS, code \ 16 + 1, 1) & Mid(HEX_DIGITS, code Mod 16 + 1, 1)
        End If
    Next k
    ParityCodec_Quote = quoted
End Function

' The text for a token ParityCodec_Quote writes. Any other token is refused.
Public Function ParityCodec_Unquote(ByVal quoted As String) As String
    Dim k As Long
    Dim high As Long
    Dim low As Long
    Dim plain As String
    k = 1
    Do While k <= Len(quoted)
        If Mid(quoted, k, 1) = "%" Then
            high = InStr(HEX_DIGITS, Mid(quoted, k + 1, 1))
            low = InStr(HEX_DIGITS, Mid(quoted, k + 2, 1))
            If k + 2 > Len(quoted) Or high = 0 Or low = 0 Then Refuse "Not a quoted text: " & quoted
            plain = plain & Chr((high - 1) * 16 + low - 1)
            k = k + 3
        Else
            plain = plain & Mid(quoted, k, 1)
            k = k + 1
        End If
    Loop
    If ParityCodec_Quote(plain) <> quoted Then Refuse "Not a quoted text: " & quoted
    ParityCodec_Unquote = plain
End Function

' One ledger line: trial, policy, year and 1-based field index, then the number.
Public Function ParityCodec_LedgerLine(ByVal trial As Long, ByVal policy As Long, ByVal planYear As Long, _
                                       ByVal fieldIndex As Long, ByVal x As Double) As String
    ParityCodec_LedgerLine = CStr(trial) & " " & CStr(policy) & " " & CStr(planYear) & " " & _
        CStr(fieldIndex) & " " & ParityCodec_Encode(x)
End Function
