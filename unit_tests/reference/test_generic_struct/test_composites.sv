////////////////////////////////////////////////////////////////////////////////
// AlphaBender
////////////////////////////////////////////////////////////////////////////////
module AlphaBender (
	input logic [7:0] in1_r,
	input logic [7:0] in1_g,
	input logic [7:0] in1_b,

	input logic [7:0] in2_r,
	input logic [7:0] in2_g,
	input logic [7:0] in2_b,

	input logic [7:0] alpha,
	output logic [7:0] outp_r,
	output logic [7:0] outp_g,
	output logic [7:0] outp_b
);

	logic [15:0] pix1;
	logic [15:0] pix2;
	logic [16:0] u7_output_port;
	logic [15:0] pix1_1;
	logic [15:0] pix2_1;
	logic [16:0] u17_output_port;
	logic [15:0] pix1_2;
	logic [15:0] pix2_2;
	logic [16:0] u27_output_port;

	assign pix1 = in1_r * alpha;
	assign pix2 = in2_r * {8'hff - alpha};
	assign outp_r = u7_output_port[15:8];
	assign pix1_1 = in1_g * alpha;
	assign pix2_1 = in2_g * {8'hff - alpha};
	assign outp_g = u17_output_port[15:8];
	assign pix1_2 = in1_b * alpha;
	assign pix2_2 = in2_b * {8'hff - alpha};
	assign outp_b = u27_output_port[15:8];

	assign u7_output_port = pix1 + pix2 + 17'b0 + 8'hff - 1'h1;
	assign u17_output_port = pix1_1 + pix2_1 + 17'b0 + 8'hff - 1'h1;
	assign u27_output_port = pix1_2 + pix2_2 + 17'b0 + 8'hff - 1'h1;
endmodule


