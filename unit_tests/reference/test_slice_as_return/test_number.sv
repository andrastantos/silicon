////////////////////////////////////////////////////////////////////////////////
// Top
////////////////////////////////////////////////////////////////////////////////
module Top (
	output logic [4:0] out_a,
	output logic [7:0] out_b,
	input logic [3:0] in_a,
	input logic [3:0] in_b,
	input logic in_c
);

	logic signed [5:0] new_val;
	logic signed [5:0] new_val_1;
	logic [7:0] daa_res;

	assign new_val_1 = in_c ? $signed({$signed({1'b0, in_a}) - $signed({1'b0, 1'h1}) + 5'sb0}) : $signed({1'b0, in_a + 1'h1 + 5'b0});
	assign new_val = in_c ? $signed({$signed({1'b0, in_a}) - $signed({1'b0, 1'h1}) + 5'sb0}) : $signed({1'b0, in_a + 1'h1 + 5'b0});
	assign daa_res = {new_val_1[3:0], new_val[3:0]};
	assign out_a = in_b + new_val[4] + 5'b0 + new_val_1[4];

	assign out_b = daa_res;
endmodule


