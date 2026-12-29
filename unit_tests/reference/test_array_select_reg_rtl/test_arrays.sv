////////////////////////////////////////////////////////////////////////////////
// _HoldArray
////////////////////////////////////////////////////////////////////////////////
module _HoldArray (
	input logic clk,
	input logic load,
	input logic [7:0] in_array_element_0,
	input logic [7:0] in_array_element_1,
	input logic [7:0] in_array_element_2,
	input logic [7:0] in_array_element_3,

	output logic [7:0] out_port_element_0,
	output logic [7:0] out_port_element_1,
	output logic [7:0] out_port_element_2,
	output logic [7:0] out_port_element_3
);

	logic [7:0] state_element_0;
	logic [7:0] state_element_1;
	logic [7:0] state_element_2;
	logic [7:0] state_element_3;

	always_ff @(posedge clk) state_element_0 <= (load ? in_array_element_0 : state_element_0);
	always_ff @(posedge clk) state_element_1 <= (load ? in_array_element_1 : state_element_1);
	always_ff @(posedge clk) state_element_2 <= (load ? in_array_element_2 : state_element_2);
	always_ff @(posedge clk) state_element_3 <= (load ? in_array_element_3 : state_element_3);

	assign out_port_element_0 = state_element_0;
	assign out_port_element_1 = state_element_1;
	assign out_port_element_2 = state_element_2;
	assign out_port_element_3 = state_element_3;
endmodule


