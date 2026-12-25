////////////////////////////////////////////////////////////////////////////////
// AlphaBender
////////////////////////////////////////////////////////////////////////////////
module AlphaBender (
	input logic [11:0] in1_b,
	input logic [11:0] in1_g,
	input logic [11:0] in1_r,

	input logic [11:0] in2_b,
	input logic [11:0] in2_g,
	input logic [11:0] in2_r,

	input logic [7:0] alpha,
	output logic [11:0] outp_b,
	output logic [11:0] outp_g,
	output logic [11:0] outp_r
);

	logic [19:0] pix1;
	logic [19:0] pix2;
	logic [20:0] u5_output_port;
	logic [19:0] pix1_1;
	logic [19:0] pix2_1;
	logic [20:0] u13_output_port;
	logic [19:0] pix1_2;
	logic [19:0] pix2_2;
	logic [20:0] u21_output_port;
	logic [11:0] result_r;
	logic [11:0] result_g;
	logic [11:0] result_b;

	assign pix1 = in1_r * alpha;
	assign pix2 = in2_r * {8'hff - alpha};
	assign result_r = u5_output_port[19:8];
	assign pix1_1 = in1_g * alpha;
	assign pix2_1 = in2_g * {8'hff - alpha};
	assign result_g = u13_output_port[19:8];
	assign pix1_2 = in1_b * alpha;
	assign pix2_2 = in2_b * {8'hff - alpha};
	assign result_b = u21_output_port[19:8];

	assign u5_output_port = pix1 + pix2 + 21'b0 + 7'h7f;
	assign u13_output_port = pix1_1 + pix2_1 + 21'b0 + 7'h7f;
	assign u21_output_port = pix1_2 + pix2_2 + 21'b0 + 7'h7f;
	assign outp_r = result_r;
	assign outp_g = result_g;
	assign outp_b = result_b;
endmodule


