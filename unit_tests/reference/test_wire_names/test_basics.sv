////////////////////////////////////////////////////////////////////////////////
// top
////////////////////////////////////////////////////////////////////////////////
module top (
	output logic out_a,
	output logic out_b,
	output logic out_aa,
	output logic out_bb,
	input logic in_a,
	input logic in_b
);

	logic aa;
	logic a;
	logic bb;
	logic b;

	assign aa = in_a;
	assign bb = in_b;

	assign out_a = aa;
	assign out_aa = aa;
	assign a = aa;
	assign out_b = bb;
	assign out_bb = bb;
	assign b = bb;
endmodule


