<?php
// Conformance fixture: known escapes and one function of known complexity.

/**
 * decoys: a docblock tag is not the error-silencing operator
 * @param string $path
 * @return string
 */
function read(string $path): string
{
    $text = @file_get_contents($path);
    $size = @$sizes[$path];
    /** @phpstan-ignore-next-line */
    return $text . $size;
}

/** @codeCoverageIgnore */
function later(): void {}

function testLater($case): void
{
    $case->markTestSkipped('later');
}

// decoy: an address in a string
$mail = "someone@example.com";

function branchy(int $n): int
{
    if ($n == 1) { return 1; }
    if ($n == 2) { return 2; }
    if ($n == 3) { return 3; }
    if ($n == 4) { return 4; }
    return 0;
}
