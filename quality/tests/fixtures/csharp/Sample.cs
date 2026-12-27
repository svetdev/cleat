// Conformance fixture: known escapes and one function of known complexity.
#pragma warning disable CS8618
#nullable disable
using System.Diagnostics.CodeAnalysis;

[SuppressMessage("Design", "CA1031")]
[ExcludeFromCodeCoverage]
public class Sample
{
    [Fact(Skip = "later")]
    public void Skipped() { }

    public int Length(string? text) => text!.Length;

    // decoys: a bang that negates, an inequality, a bang inside a string, a sentence that ends in one
    public bool Decoys(bool ready, int n) => !ready && n != 2 && "stop!".Length > 0; // done!

    public int Branchy(int n)
    {
        if (n == 1) { return 1; }
        if (n == 2) { return 2; }
        if (n == 3) { return 3; }
        if (n == 4) { return 4; }
        return 0;
    }
}
