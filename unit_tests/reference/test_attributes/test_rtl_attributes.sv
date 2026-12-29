////////////////////////////////////////////////////////////////////////////////
// top
////////////////////////////////////////////////////////////////////////////////
module top (
	input logic clk,
	input logic select_b,
	(* pin = 5 *) input logic [3:0] a,
	input logic [3:0] b,
	input logic [3:0] pair_a_x,
	input logic pair_a_y,

	input logic [3:0] pair_b_x,
	input logic pair_b_y,

	output logic [3:0] registered,
	output logic [3:0] expression,
	(* note = "a \"quoted\" \\ text", number = 3 *) output logic [3:0] xored,
	output logic [3:0] pair_registered_x,
	output logic pair_registered_y,

	output logic [3:0] pair_selected_x,
	output logic pair_selected_y,

	output logic [3:0] from_instance
);

	(* ASYNC_REG = "TRUE", keep *) logic [3:0] stage;
	(* keep *) logic [3:0] u1_output_port;
	(* preserve, only_x *) logic [3:0] pair_x;
	(* preserve *) logic pair_y;
	(* keep = 0 *) logic [3:0] u5_output_port_x;
	(* keep = 0 *) logic u5_output_port_y;
	(* keep *) logic [3:0] sum;

	always_ff @(posedge clk) stage <= a;
	assign u1_output_port = a & b;
	assign expression = u1_output_port | b;
	assign xored = a ^ b;
	always_ff @(posedge clk) pair_x <= pair_a_x;
	always_ff @(posedge clk) pair_y <= pair_a_y;
	assign u5_output_port_x = select_b ? pair_b_x : pair_a_x;
	assign u5_output_port_y = select_b ? pair_b_y : pair_a_y;
	always_ff @(posedge clk) pair_selected_x <= u5_output_port_x;
	always_ff @(posedge clk) pair_selected_y <= u5_output_port_y;

	_AddOne add_one (
		.data_in(b),
		.data_out(sum)
	);

	assign registered = stage;
	assign pair_registered_x = pair_x;
	assign pair_registered_y = pair_y;
	assign from_instance = sum;
endmodule


////////////////////////////////////////////////////////////////////////////////
// _AddOne
////////////////////////////////////////////////////////////////////////////////
module _AddOne (
	input logic [3:0] data_in,
	output logic [3:0] data_out
);

	logic [4:0] u_output_port;

	assign data_out = u_output_port[3:0];

	assign u_output_port = data_in + 1'h1 + 5'b0;
endmodule


