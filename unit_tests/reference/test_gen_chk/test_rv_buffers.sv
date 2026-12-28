////////////////////////////////////////////////////////////////////////////////
// top
////////////////////////////////////////////////////////////////////////////////
module top (
	input logic clk,
	input logic rst
);

	logic data_ready;
	logic data_valid;
	logic [7:0] data_data;

	Generator generator (
		.output_port_ready(data_ready),
		.output_port_valid(data_valid),
		.output_port_data(data_data),

		.clock_port(clk),
		.reset_port(rst)
	);

	Checker checker_module (
		.input_port_ready(data_ready),
		.input_port_valid(data_valid),
		.input_port_data(data_data),

		.clock_port(clk),
		.reset_port(rst)
	);

endmodule


////////////////////////////////////////////////////////////////////////////////
// Checker
////////////////////////////////////////////////////////////////////////////////
module Checker (
	output logic input_port_ready,
	input logic input_port_valid,
	input logic [7:0] input_port_data,

	input logic clock_port,
	input logic reset_port
);

	logic [7:0] data_members_data;

	assign input_port_ready = 1'hx;
	assign data_members_data = input_port_data;
endmodule


////////////////////////////////////////////////////////////////////////////////
// Generator
////////////////////////////////////////////////////////////////////////////////
module Generator (
	input logic output_port_ready,
	output logic output_port_valid,
	output logic [7:0] output_port_data,

	input logic clock_port,
	input logic reset_port
);

	logic [7:0] data_members_data;

	assign output_port_valid = 1'hx;
	assign output_port_data = 8'hx;
	assign data_members_data = 8'hx;
endmodule


